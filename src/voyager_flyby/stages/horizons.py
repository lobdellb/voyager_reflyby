"""Fetch and load Saturn-relative Voyager 1 state vectors."""

from __future__ import annotations

import csv
import logging
import os
import sqlite3
import tempfile
import urllib.parse
import urllib.request
from datetime import UTC, datetime, timedelta
from io import StringIO
from pathlib import Path

from voyager_flyby import config
from voyager_flyby.db import (
    connect,
    delete_completion,
    is_complete,
    record_completion,
)

STAGE = "horizons"
LOGGER = logging.getLogger(__name__)


def setup(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS horizons_state (
            time    TIMESTAMP PRIMARY KEY,
            x_km    REAL NOT NULL,
            y_km    REAL NOT NULL,
            z_km    REAL NOT NULL,
            vx_km_s REAL NOT NULL,
            vy_km_s REAL NOT NULL,
            vz_km_s REAL NOT NULL
        )
        """
    )
    connection.commit()


def metadata_bounds(
    connection: sqlite3.Connection,
) -> tuple[datetime, datetime]:
    first = connection.execute(
        """
        SELECT image_time
        FROM image_metadata
        WHERE image_time IS NOT NULL
        ORDER BY image_time ASC
        LIMIT 1
        """
    ).fetchone()
    last = connection.execute(
        """
        SELECT image_time
        FROM image_metadata
        WHERE image_time IS NOT NULL
        ORDER BY image_time DESC
        LIMIT 1
        """
    ).fetchone()
    if first is None or last is None:
        raise ValueError("cannot fetch Horizons state without image timestamps")
    padding = timedelta(days=config.HORIZONS_PAD_DAYS)
    return first["image_time"] - padding, last["image_time"] + padding


def _quoted(value: str | int) -> str:
    return f"'{value}'"


def request_url(start: datetime, stop: datetime) -> str:
    parameters = {
        "format": "text",
        "COMMAND": _quoted(config.HORIZONS_TARGET_ID),
        "OBJ_DATA": _quoted("NO"),
        "MAKE_EPHEM": _quoted("YES"),
        "EPHEM_TYPE": _quoted("VECTORS"),
        "CENTER": _quoted(f"500@{config.HORIZONS_CENTER_ID}"),
        "START_TIME": _quoted(start.astimezone(UTC).strftime("%Y-%m-%d %H:%M")),
        "STOP_TIME": _quoted(stop.astimezone(UTC).strftime("%Y-%m-%d %H:%M")),
        "STEP_SIZE": _quoted(f"{config.HORIZONS_CADENCE_MINUTES}m"),
        "VEC_TABLE": _quoted(2),
        "CSV_FORMAT": _quoted("YES"),
    }
    return f"{config.HORIZONS_API_URL}?{urllib.parse.urlencode(parameters)}"


def _download(start: datetime, stop: datetime) -> bytes:
    request = urllib.request.Request(
        request_url(start, stop),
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


def _calendar_datetime(value: str) -> datetime:
    cleaned = value.strip()
    if not cleaned.startswith("A.D. "):
        raise ValueError(f"unsupported Horizons calendar date: {value!r}")
    return datetime.strptime(
        cleaned.removeprefix("A.D. "),
        "%Y-%b-%d %H:%M:%S.%f",
    ).replace(tzinfo=UTC)


def parse_response(
    raw: bytes | str,
) -> list[tuple[datetime, float, float, float, float, float, float]]:
    text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
    try:
        body = text.split("$$SOE", 1)[1].split("$$EOE", 1)[0]
    except IndexError as error:
        summary = " ".join(text.strip().split())[:300]
        raise ValueError(f"Horizons response has no vector table: {summary}") from error

    result = []
    for row in csv.reader(StringIO(body)):
        fields = [field.strip() for field in row]
        if not fields or not fields[0]:
            continue
        if len(fields) < 8:
            raise ValueError(f"short Horizons vector row: {row!r}")
        try:
            result.append(
                (
                    _calendar_datetime(fields[1]),
                    *(float(value) for value in fields[2:8]),
                )
            )
        except ValueError as error:
            raise ValueError(f"invalid Horizons vector row: {row!r}") from error
    if not result:
        raise ValueError("Horizons vector table is empty")
    return result


def log_coverage(connection: sqlite3.Connection) -> tuple[int, int]:
    bounds = connection.execute(
        "SELECT MIN(time) AS start, MAX(time) AS stop FROM horizons_state"
    ).fetchone()
    null_count = connection.execute(
        "SELECT COUNT(*) AS count FROM image_metadata WHERE image_time IS NULL"
    ).fetchone()["count"]
    outside = connection.execute(
        """
        SELECT COUNT(*) AS count,
               MIN(image_time) AS start,
               MAX(image_time) AS stop
        FROM image_metadata
        WHERE image_time IS NOT NULL
          AND (image_time < ? OR image_time > ?)
        """,
        (bounds["start"], bounds["stop"]),
    ).fetchone()
    if null_count:
        LOGGER.warning("%d image rows have no time and cannot be checked", null_count)
    if outside["count"]:
        LOGGER.warning(
            "%d image times fall outside Horizons coverage (%s to %s)",
            outside["count"],
            outside["start"],
            outside["stop"],
        )
    return int(null_count), int(outside["count"])


def run() -> int:
    connection = connect()
    setup(connection)
    try:
        from voyager_flyby.pipeline import effectively_complete

        if effectively_complete(connection, STAGE, ""):
            return 0
        if is_complete(connection, STAGE, ""):
            with connection:
                delete_completion(connection, STAGE, "")
        start, stop = metadata_bounds(connection)
        path = Path(config.EXTERNAL_DIR) / "horizons" / "state.txt"
        if not path.is_file():
            _atomic_write(path, _download(start, stop))
        vectors = parse_response(path.read_bytes())
        with connection:
            connection.execute("DELETE FROM horizons_state")
            connection.executemany(
                """
                INSERT INTO horizons_state(
                    time, x_km, y_km, z_km, vx_km_s, vy_km_s, vz_km_s
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                vectors,
            )
            record_completion(connection, STAGE, "")
        log_coverage(connection)
        return 1
    finally:
        connection.close()
