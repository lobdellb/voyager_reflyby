"""Fetch and load Voyager state vectors from JPL Horizons."""

from __future__ import annotations

import csv
import logging
import os
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import requests

from voyager_flyby import config, db, pipeline
from voyager_flyby.stages import ingest

STAGE = "horizons"
API_URL = "https://ssd.jpl.nasa.gov/api/horizons.api"
LOGGER = logging.getLogger(__name__)


def setup(connection: sqlite3.Connection) -> None:
    ingest.setup(connection)
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS horizons_state (
            time TIMESTAMP PRIMARY KEY,
            x_km REAL NOT NULL,
            y_km REAL NOT NULL,
            z_km REAL NOT NULL,
            vx_km_s REAL NOT NULL,
            vy_km_s REAL NOT NULL,
            vz_km_s REAL NOT NULL
        )
        """
    )


def input_ids(connection: sqlite3.Connection) -> list[str]:
    ingest.setup(connection)
    row = connection.execute("SELECT COUNT(*) AS count FROM image_metadata").fetchone()
    return [""] if row["count"] else []


def raw_path() -> Path:
    return config.EXTERNAL_DIR / "horizons" / "state.txt"


def _image_range(connection: sqlite3.Connection) -> tuple[datetime, datetime]:
    first = connection.execute(
        "SELECT image_time FROM image_metadata ORDER BY image_time ASC LIMIT 1"
    ).fetchone()
    last = connection.execute(
        "SELECT image_time FROM image_metadata ORDER BY image_time DESC LIMIT 1"
    ).fetchone()
    if first is None or last is None:
        raise ValueError("cannot fetch Horizons state without ingested image times")
    padding = timedelta(days=config.HORIZONS_PAD_DAYS)
    return first["image_time"] - padding, last["image_time"] + padding


def fetch(connection: sqlite3.Connection) -> Path:
    target = raw_path()
    if target.is_file():
        return target
    start, stop = _image_range(connection)
    response = requests.get(
        API_URL,
        params={
            "format": "text",
            "COMMAND": f"'{config.HORIZONS_TARGET_ID}'",
            "CENTER": f"'500@{config.HORIZONS_CENTER_ID}'",
            "EPHEM_TYPE": "VECTORS",
            "START_TIME": f"'{start.strftime('%Y-%m-%d %H:%M')}'",
            "STOP_TIME": f"'{stop.strftime('%Y-%m-%d %H:%M')}'",
            "STEP_SIZE": f"'{config.HORIZONS_CADENCE_MINUTES} m'",
            "OUT_UNITS": "KM-S",
            "CSV_FORMAT": "YES",
            "VEC_TABLE": "2",
            "VEC_CORR": "NONE",
        },
        timeout=config.HTTP_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    if "$$SOE" not in response.text or "$$EOE" not in response.text:
        raise ValueError("Horizons response does not contain a vector table")
    temporary = pipeline.atomic_path(target)
    try:
        with temporary.open("w", encoding="utf-8") as handle:
            handle.write(response.text)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def _parse_time(value: str) -> datetime:
    value = value.strip().removeprefix("A.D. ")
    for pattern in (
        "%Y-%b-%d %H:%M:%S.%f",
        "%Y-%b-%d %H:%M:%S",
        "%Y-%m-%d %H:%M:%S.%f",
        "%Y-%m-%d %H:%M:%S",
    ):
        try:
            return datetime.strptime(value, pattern).replace(tzinfo=UTC)
        except ValueError:
            pass
    raise ValueError(f"invalid Horizons timestamp {value!r}")


def parse_text(
    text: str,
) -> list[tuple[datetime, float, float, float, float, float, float]]:
    if "$$SOE" not in text or "$$EOE" not in text:
        raise ValueError("missing Horizons vector table sentinels")
    body = text.split("$$SOE", 1)[1].split("$$EOE", 1)[0]
    result = []
    for row in csv.reader(line for line in body.splitlines() if line.strip()):
        cells = [cell.strip() for cell in row]
        if len(cells) < 8:
            raise ValueError(f"malformed Horizons vector row: {row!r}")
        result.append(
            (
                _parse_time(cells[1]),
                float(cells[2]),
                float(cells[3]),
                float(cells[4]),
                float(cells[5]),
                float(cells[6]),
                float(cells[7]),
            )
        )
    if not result:
        raise ValueError("Horizons vector table is empty")
    return result


def _coverage_check(connection: sqlite3.Connection) -> None:
    coverage = connection.execute(
        "SELECT MIN(time) AS first, MAX(time) AS last FROM horizons_state"
    ).fetchone()
    outside = connection.execute(
        """
        SELECT COUNT(*) AS count, MIN(image_time) AS first, MAX(image_time) AS last
        FROM image_metadata WHERE image_time < ? OR image_time > ?
        """,
        (coverage["first"], coverage["last"]),
    ).fetchone()
    if outside["count"]:
        LOGGER.warning(
            "%s image timestamps outside Horizons coverage: %s to %s",
            outside["count"],
            outside["first"],
            outside["last"],
        )


def load(connection: sqlite3.Connection, path: Path) -> None:
    rows = parse_text(path.read_text(encoding="utf-8"))
    with db.transaction(connection):
        connection.execute("DELETE FROM horizons_state")
        connection.executemany(
            """
            INSERT INTO horizons_state(
                time, x_km, y_km, z_km, vx_km_s, vy_km_s, vz_km_s
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
        db.mark_complete(connection, STAGE, "")
    _coverage_check(connection)


def run(connection: sqlite3.Connection) -> int:
    setup(connection)
    pending = pipeline.pending_ids(connection, STAGE, input_ids(connection))
    if not pending:
        return 0
    load(connection, fetch(connection))
    return 1
