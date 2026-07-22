"""Fetch and load PDS OPUS geometry metadata."""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import requests

from voyager_flyby import config, db, pipeline
from voyager_flyby.stages import ingest

STAGE = "opus"
API_ROOT = "https://opus.pds-rings.seti.org/opus/api"


def setup(connection: sqlite3.Connection) -> None:
    ingest.setup(connection)
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS opus_geometry (
            product_id TEXT PRIMARY KEY,
            phase_angle_deg REAL,
            sub_spacecraft_latitude_deg REAL,
            sub_spacecraft_longitude_deg REAL,
            ring_intercept_distance_km REAL,
            opus_json TEXT NOT NULL,
            FOREIGN KEY(product_id) REFERENCES image_metadata(product_id)
        )
        """
    )


def input_ids(connection: sqlite3.Connection) -> list[str]:
    setup(connection)
    return [
        row["product_id"]
        for row in connection.execute(
            "SELECT product_id FROM image_metadata ORDER BY product_id"
        )
    ]


def raw_path(product_id: str) -> Path:
    return config.EXTERNAL_DIR / "opus" / f"{product_id}.json"


def _request_json(url: str, *, params: dict[str, str] | None = None) -> Any:
    response = requests.get(url, params=params, timeout=config.HTTP_TIMEOUT_SECONDS)
    try:
        response.raise_for_status()
    except requests.HTTPError as error:
        detail = response.text.strip()[:500]
        raise RuntimeError(
            f"OPUS request failed ({response.status_code}) at {response.url}: {detail}"
        ) from error
    try:
        return response.json()
    except requests.JSONDecodeError as error:
        raise ValueError(f"OPUS returned invalid JSON from {response.url}") from error


def fetch(product_id: str) -> Path:
    target = raw_path(product_id)
    if target.is_file():
        return target
    search = _request_json(
        f"{API_ROOT}/data.json",
        params={
            "productid": product_id.split("_", 1)[0],
            "qtype-productid": "contains",
            "cols": "opusid",
            "limit": "2",
        },
    )
    page = search.get("page", []) if isinstance(search, Mapping) else []
    if len(page) > 1:
        raise ValueError(f"OPUS returned multiple observations for {product_id}")
    if page:
        opus_id = str(page[0][0])
        metadata = _request_json(f"{API_ROOT}/metadata/{opus_id}.json")
        payload = {"opus_id": opus_id, "metadata": metadata}
    else:
        payload = {"opus_id": None, "metadata": {}, "search": search}

    temporary = pipeline.atomic_path(target)
    try:
        with temporary.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def _flatten(value: Any) -> dict[str, Any]:
    flattened: dict[str, Any] = {}
    if isinstance(value, Mapping):
        for key, item in value.items():
            flattened[str(key).lower()] = item
            flattened.update(_flatten(item))
    elif isinstance(value, list):
        for item in value:
            flattened.update(_flatten(item))
    return flattened


def _number(fields: dict[str, Any], *names: str) -> float | None:
    for name in names:
        value = fields.get(name.lower())
        if value is None or str(value).strip().upper() in {"", "N/A", "NULL", "NONE"}:
            continue
        if isinstance(value, (list, tuple)) and value:
            numeric = [float(item) for item in value if str(item).upper() != "N/A"]
            return sum(numeric) / len(numeric) if numeric else None
        try:
            return float(value)
        except (TypeError, ValueError):
            continue
    return None


def parse_payload(
    payload: Any,
) -> tuple[float | None, float | None, float | None, float | None]:
    fields = _flatten(payload)
    return (
        _number(
            fields,
            "phase1",
            "ringgeophase1",
            "ringgeocenterphase",
            "surfacegeosaturn_centerphaseangle",
        ),
        _number(
            fields,
            "sub_observer_planetographic_latitude1",
            "surfacegeosaturn_subobserverplanetographiclatitude1",
        ),
        _number(
            fields,
            "sub_observer_iau_longitude1",
            "surfacegeosaturn_subobserveriaulongitude1",
            "ringgeosubobserveriaulongitude1",
        ),
        _number(
            fields,
            "ring_center_distance",
            "ringgeoringcenterdistance",
            "ringgeodistance",
        ),
    )


def load(connection: sqlite3.Connection, product_id: str, path: Path) -> None:
    setup(connection)
    with path.open(encoding="utf-8") as handle:
        payload = json.load(handle)
    phase, latitude, longitude, distance = parse_payload(payload)
    with db.transaction(connection):
        connection.execute(
            """
            INSERT INTO opus_geometry(
                product_id, phase_angle_deg, sub_spacecraft_latitude_deg,
                sub_spacecraft_longitude_deg, ring_intercept_distance_km, opus_json
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(product_id) DO UPDATE SET
                phase_angle_deg = excluded.phase_angle_deg,
                sub_spacecraft_latitude_deg = excluded.sub_spacecraft_latitude_deg,
                sub_spacecraft_longitude_deg = excluded.sub_spacecraft_longitude_deg,
                ring_intercept_distance_km = excluded.ring_intercept_distance_km,
                opus_json = excluded.opus_json
            """,
            (
                product_id,
                phase,
                latitude,
                longitude,
                distance,
                json.dumps(payload, sort_keys=True),
            ),
        )
        db.mark_complete(connection, STAGE, product_id)


def run(connection: sqlite3.Connection) -> int:
    setup(connection)
    pending = pipeline.pending_ids(connection, STAGE, input_ids(connection))
    for product_id in pending:
        load(connection, product_id, fetch(product_id))
    return len(pending)
