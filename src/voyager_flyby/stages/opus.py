"""Fetch and load OPUS geometry metadata."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import tempfile
import urllib.request
from pathlib import Path
from typing import Any

from voyager_flyby import config
from voyager_flyby.db import (
    connect,
    delete_completion,
    is_complete,
    record_completion,
)

STAGE = "opus"
_PRODUCT_PATTERN = re.compile(r"^(C\d+)_GEOMED\.IMG$", re.IGNORECASE)


def setup(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS opus_geometry (
            product_id                       TEXT PRIMARY KEY,
            phase_angle_deg                  REAL,
            sub_spacecraft_latitude_deg      REAL,
            sub_spacecraft_longitude_deg     REAL,
            ring_intercept_distance_km       REAL,
            opus_json                        TEXT NOT NULL
        )
        """
    )
    connection.commit()


def input_ids(connection: sqlite3.Connection) -> list[str]:
    try:
        rows = connection.execute(
            "SELECT product_id FROM image_metadata ORDER BY product_id"
        )
    except sqlite3.OperationalError:
        return []
    return [row["product_id"] for row in rows]


def opus_id(product_id: str) -> str:
    match = _PRODUCT_PATTERN.fullmatch(product_id)
    if match is None:
        raise ValueError(f"cannot derive an OPUS ID from {product_id!r}")
    return f"vg-iss-1-s-{match.group(1).lower()}"


def _download(product_id: str) -> bytes:
    url = f"{config.OPUS_API_URL.rstrip('/')}/{opus_id(product_id)}.json"
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "voyager-flyby/0.1"},
    )
    with urllib.request.urlopen(
        request,
        timeout=config.HTTP_TIMEOUT_SECONDS,
    ) as response:
        return response.read()


def _atomic_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        dir=path.parent,
        prefix=f".{path.name}.",
        suffix=".tmp",
    )
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_name, path)
    except BaseException:
        Path(temporary_name).unlink(missing_ok=True)
        raise


def _float_at(
    response: dict[str, Any],
    section: str,
    field: str,
) -> float | None:
    value = response.get(section, {}).get(field)
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError) as error:
        raise ValueError(
            f"OPUS field {section}/{field} is not numeric: {value!r}"
        ) from error


def parse_response(
    raw: bytes | str,
) -> tuple[
    float | None,
    float | None,
    float | None,
    float | None,
    str,
]:
    try:
        response = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise ValueError(f"invalid OPUS JSON: {error}") from error
    if not isinstance(response, dict) or "PDS Constraints" not in response:
        raise ValueError("OPUS response lacks PDS Constraints")

    surface = "Saturn Surface Geometry Constraints"
    rings = "Ring Geometry Constraints"
    return (
        _float_at(response, surface, "SURFACEGEOsaturn_centerphaseangle1"),
        _float_at(
            response,
            surface,
            "SURFACEGEOsaturn_subobserverplanetographiclatitude1",
        ),
        _float_at(
            response,
            surface,
            "SURFACEGEOsaturn_subobserverIAUlongitude1",
        ),
        _float_at(response, rings, "RINGGEOringcenterdistance1"),
        json.dumps(response, sort_keys=True),
    )


def run() -> int:
    connection = connect()
    setup(connection)
    processed = 0
    try:
        from voyager_flyby.pipeline import pending_ids

        for product_id in pending_ids(connection, STAGE):
            if is_complete(connection, STAGE, product_id):
                with connection:
                    delete_completion(connection, STAGE, product_id)
            path = Path(config.EXTERNAL_DIR) / "opus" / f"{product_id}.json"
            if not path.is_file():
                _atomic_write(path, _download(product_id))
            values = parse_response(path.read_bytes())
            with connection:
                connection.execute(
                    """
                    INSERT INTO opus_geometry(
                        product_id,
                        phase_angle_deg,
                        sub_spacecraft_latitude_deg,
                        sub_spacecraft_longitude_deg,
                        ring_intercept_distance_km,
                        opus_json
                    )
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(product_id) DO UPDATE SET
                        phase_angle_deg = excluded.phase_angle_deg,
                        sub_spacecraft_latitude_deg =
                            excluded.sub_spacecraft_latitude_deg,
                        sub_spacecraft_longitude_deg =
                            excluded.sub_spacecraft_longitude_deg,
                        ring_intercept_distance_km =
                            excluded.ring_intercept_distance_km,
                        opus_json = excluded.opus_json
                    """,
                    (product_id, *values),
                )
                record_completion(connection, STAGE, product_id)
            processed += 1
    finally:
        connection.close()
    return processed
