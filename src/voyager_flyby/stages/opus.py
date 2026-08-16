"""Fetch and load PDS OPUS geometry metadata."""

from __future__ import annotations

import json
import logging
import sqlite3
from pathlib import Path
from typing import Any

import requests

from voyager_flyby import config, db
from voyager_flyby.io.files import atomic_write_json
from voyager_flyby.stages import ingest

STAGE = "opus"
LOGGER = logging.getLogger(__name__)

OPUS_GEOMETRY_SCHEMA = """
CREATE TABLE IF NOT EXISTS opus_geometry (
    product_id TEXT PRIMARY KEY,
    phase_angle_deg REAL,
    sub_spacecraft_latitude_deg REAL,
    sub_spacecraft_longitude_deg REAL,
    ring_intercept_distance_km REAL,
    opus_json TEXT NOT NULL
)
"""

# Confirmed against OPUS metadata for vg-iss-1-s-c3473306 on 2026-07-28.
OPUS_FIELDS = {
    "phase_angle_deg": (
        "Saturn Surface Geometry Constraints",
        "SURFACEGEOsaturn_phase1",
    ),
    "sub_spacecraft_latitude_deg": (
        "Saturn Surface Geometry Constraints",
        "SURFACEGEOsaturn_subobserverplanetographiclatitude1",
    ),
    "sub_spacecraft_longitude_deg": (
        "Saturn Surface Geometry Constraints",
        "SURFACEGEOsaturn_subobserverIAUlongitude1",
    ),
    "ring_intercept_distance_km": (
        "Ring Geometry Constraints",
        "RINGGEOrangetoringintercept1",
    ),
}


def setup(connection: sqlite3.Connection) -> None:
    connection.execute(OPUS_GEOMETRY_SCHEMA)
    connection.commit()


def input_product_ids(connection: sqlite3.Connection) -> list[str]:
    return ingest.input_product_ids(connection)


def raw_path(
    product_id: str,
    external_dir: str | Path | None = None,
) -> Path:
    return Path(external_dir or config.EXTERNAL_DIR) / "opus" / f"{product_id}.json"


def artifact_exists(
    product_id: str,
    external_dir: str | Path | None = None,
) -> bool:
    return raw_path(product_id, external_dir).is_file()


def planet_code(pvl_json: str) -> str:
    """Derive the OPUS planetary-system code from preserved mission phase."""
    try:
        payload = json.loads(pvl_json)
    except json.JSONDecodeError as error:
        raise ValueError(f"invalid pvl_json while deriving OPUS ID: {error}") from error
    phase = str(payload.get("MISSION_PHASE_NAME", "")).upper()
    for planet, code in config.OPUS_PLANET_CODES.items():
        if planet in phase:
            return code
    raise ValueError(
        f"cannot derive OPUS planetary system from MISSION_PHASE_NAME {phase!r}"
    )


def opus_id(product_id: str, system_code: str = "s") -> str:
    """Convert a PDS GEOMED product ID to the OPUS observation ID."""
    image_id = product_id.upper().removesuffix(".IMG").removesuffix(".LBL")
    image_id = image_id.split("_", 1)[0].lower()
    return f"vg-iss-1-{system_code}-{image_id}"


def fetch(
    product_id: str,
    destination: str | Path,
    *,
    system_code: str = "s",
    session: requests.Session | None = None,
) -> None:
    """Fetch one raw OPUS metadata response."""
    client = session or requests
    response = client.get(
        config.OPUS_METADATA_URL.format(
            opus_id=opus_id(product_id, system_code=system_code)
        ),
        timeout=config.HTTP_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise ValueError(f"OPUS response for {product_id} is not a JSON object")
    atomic_write_json(destination, payload)


def _optional_float(payload: dict[str, Any], path: tuple[str, str]) -> float | None:
    section, field = path
    section_value = payload.get(section)
    if not isinstance(section_value, dict):
        return None
    value = section_value.get(field)
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        raise ValueError(
            f"invalid OPUS numeric field {section}.{field}: {value!r}"
        ) from None


def parse_and_load(
    connection: sqlite3.Connection,
    product_id: str,
    source: str | Path,
) -> None:
    """Parse one saved response and load its curated geometry."""
    try:
        payload = json.loads(Path(source).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"could not read OPUS response {source}: {error}") from error
    if not isinstance(payload, dict):
        raise ValueError(f"OPUS response {source} is not a JSON object")
    values = {
        column: _optional_float(payload, field_path)
        for column, field_path in OPUS_FIELDS.items()
    }
    connection.execute(
        """
        INSERT INTO opus_geometry(
            product_id, phase_angle_deg, sub_spacecraft_latitude_deg,
            sub_spacecraft_longitude_deg, ring_intercept_distance_km, opus_json
        )
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(product_id) DO UPDATE SET
            phase_angle_deg = excluded.phase_angle_deg,
            sub_spacecraft_latitude_deg = excluded.sub_spacecraft_latitude_deg,
            sub_spacecraft_longitude_deg = excluded.sub_spacecraft_longitude_deg,
            ring_intercept_distance_km = excluded.ring_intercept_distance_km,
            opus_json = excluded.opus_json
        """,
        (
            product_id,
            values["phase_angle_deg"],
            values["sub_spacecraft_latitude_deg"],
            values["sub_spacecraft_longitude_deg"],
            values["ring_intercept_distance_km"],
            json.dumps(payload, sort_keys=True, ensure_ascii=False),
        ),
    )


def run(
    *,
    db_path: str | Path | None = None,
    external_dir: str | Path | None = None,
    session: requests.Session | None = None,
) -> None:
    """Fetch and load every pending product serially."""
    connection = db.connect(db_path)
    owns_session = session is None
    session = session or requests.Session()
    try:
        ingest.setup(connection)
        setup(connection)
        completed = db.completed_product_ids(connection, STAGE)
        rows = connection.execute(
            "SELECT product_id, pvl_json FROM image_metadata ORDER BY product_id"
        )
        for index, row in enumerate(rows, start=1):
            product_id = row["product_id"]
            destination = raw_path(product_id, external_dir)
            if product_id in completed and destination.is_file():
                continue
            if not destination.is_file():
                fetch(
                    product_id,
                    destination,
                    system_code=planet_code(row["pvl_json"]),
                    session=session,
                )
            with connection:
                parse_and_load(connection, product_id, destination)
                db.mark_completed(connection, STAGE, product_id)
            if index % 100 == 0:
                LOGGER.info("OPUS processed %d products", index)
    finally:
        connection.close()
        if owns_session:
            session.close()
