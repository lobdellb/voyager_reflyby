"""Fetch and load Voyager state vectors from JPL Horizons."""

from __future__ import annotations

import csv
import logging
import re
import sqlite3
from datetime import UTC, datetime, timedelta
from io import StringIO
from pathlib import Path

import requests

from voyager_flyby import config, db
from voyager_flyby.io.files import atomic_write_text
from voyager_flyby.stages import ingest

LOGGER = logging.getLogger(__name__)
STAGE = "horizons"

HORIZONS_STATE_SCHEMA = """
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


def setup(connection: sqlite3.Connection) -> None:
    connection.execute(HORIZONS_STATE_SCHEMA)
    connection.commit()


def input_product_ids(connection: sqlite3.Connection) -> list[str]:
    return [""]


def raw_path(external_dir: str | Path | None = None) -> Path:
    return Path(external_dir or config.EXTERNAL_DIR) / "horizons" / "state.txt"


def artifact_exists(
    product_id: str,
    external_dir: str | Path | None = None,
) -> bool:
    del product_id
    return raw_path(external_dir).is_file()


def image_time_range(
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
        raise ValueError("cannot fetch Horizons state: no non-null image times")
    padding = timedelta(days=config.HORIZONS_PAD_DAYS)
    return first["image_time"] - padding, last["image_time"] + padding


def request_parameters(start: datetime, stop: datetime) -> dict[str, str]:
    """Build a deterministic Horizons vector request."""
    return {
        "format": "text",
        "COMMAND": f"'{config.HORIZONS_TARGET_ID}'",
        "OBJ_DATA": "'NO'",
        "MAKE_EPHEM": "'YES'",
        "EPHEM_TYPE": "'VECTORS'",
        "CENTER": f"'500@{config.HORIZONS_CENTER_ID}'",
        "START_TIME": f"'{start.astimezone(UTC):%Y-%m-%d %H:%M}'",
        "STOP_TIME": f"'{stop.astimezone(UTC):%Y-%m-%d %H:%M}'",
        "STEP_SIZE": f"'{config.HORIZONS_CADENCE_MINUTES} m'",
        "OUT_UNITS": "'KM-S'",
        "REF_PLANE": "'ECLIPTIC'",
        "VEC_TABLE": "'2'",
        "CSV_FORMAT": "'YES'",
    }


def request_intervals(
    start: datetime,
    stop: datetime,
) -> list[tuple[datetime, datetime]]:
    """Split a long range below the Horizons response-size ceiling."""
    cadence = timedelta(minutes=config.HORIZONS_CADENCE_MINUTES)
    maximum_span = cadence * (config.HORIZONS_MAX_ROWS_PER_REQUEST - 1)
    intervals: list[tuple[datetime, datetime]] = []
    interval_start = start
    while interval_start <= stop:
        interval_stop = min(stop, interval_start + maximum_span)
        intervals.append((interval_start, interval_stop))
        interval_start = interval_stop + cadence
    return intervals


def fetch(
    connection: sqlite3.Connection,
    destination: str | Path,
    *,
    session: requests.Session | None = None,
) -> None:
    """Fetch the padded state-vector interval."""
    start, stop = image_time_range(connection)
    client = session or requests
    responses: list[str] = []
    for interval_start, interval_stop in request_intervals(start, stop):
        response = client.get(
            config.HORIZONS_API_URL,
            params=request_parameters(interval_start, interval_stop),
            timeout=config.HTTP_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        if "$$SOE" not in response.text or "$$EOE" not in response.text:
            diagnostic = response.text.strip().replace("\n", " ")[:500]
            raise ValueError(
                f"Horizons response does not contain a vector table: {diagnostic}"
            )
        responses.append(response.text)
    atomic_write_text(destination, "\n\n".join(responses))


def _parse_horizons_time(value: str) -> datetime:
    text = value.strip()
    if text.startswith("A.D."):
        text = text[4:].strip()
    for date_format in (
        "%Y-%b-%d %H:%M:%S.%f",
        "%Y-%b-%d %H:%M:%S",
    ):
        try:
            return datetime.strptime(text, date_format).replace(tzinfo=UTC)
        except ValueError:
            continue
    raise ValueError(f"invalid Horizons timestamp: {value!r}")


def parse_vectors(
    content: str,
) -> list[tuple[datetime, float, float, float, float, float, float]]:
    """Parse a CSV-formatted Horizons vector table."""
    tables = re.findall(r"\$\$SOE(.*?)\$\$EOE", content, flags=re.DOTALL)
    if not tables:
        raise ValueError("Horizons response is missing $$SOE/$$EOE markers") from None
    vectors: list[tuple[datetime, float, float, float, float, float, float]] = []
    for table in tables:
        for fields in csv.reader(StringIO(table)):
            if not fields or all(not field.strip() for field in fields):
                continue
            if len(fields) < 8:
                raise ValueError(f"malformed Horizons vector row: {fields!r}")
            try:
                vector = tuple(float(value.strip()) for value in fields[2:8])
            except ValueError:
                raise ValueError(f"invalid Horizons vector row: {fields!r}") from None
            vectors.append((_parse_horizons_time(fields[1]), *vector))
    if not vectors:
        raise ValueError("Horizons vector table is empty")
    return vectors


def parse_and_load(connection: sqlite3.Connection, source: str | Path) -> int:
    """Replace the loaded state table with a saved response."""
    try:
        content = Path(source).read_text(encoding="utf-8")
    except OSError as error:
        raise ValueError(
            f"could not read Horizons response {source}: {error}"
        ) from error
    vectors = parse_vectors(content)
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
    return len(vectors)


def log_coverage(connection: sqlite3.Connection) -> None:
    """Log null image times and timestamped images outside vector coverage."""
    null_count = connection.execute(
        "SELECT COUNT(*) FROM image_metadata WHERE image_time IS NULL"
    ).fetchone()[0]
    if null_count:
        LOGGER.warning(
            "%d image rows have null timestamps and cannot be checked", null_count
        )
    bounds = connection.execute(
        "SELECT MIN(time) AS first, MAX(time) AS last FROM horizons_state"
    ).fetchone()
    outside = connection.execute(
        """
        SELECT COUNT(*) AS count,
               MIN(image_time) AS first,
               MAX(image_time) AS last
        FROM image_metadata
        WHERE image_time IS NOT NULL
          AND (image_time < ? OR image_time > ?)
        """,
        (bounds["first"], bounds["last"]),
    ).fetchone()
    if outside["count"]:
        LOGGER.warning(
            "%d timestamped images outside Horizons coverage; span %s to %s",
            outside["count"],
            outside["first"],
            outside["last"],
        )


def run(
    *,
    db_path: str | Path | None = None,
    external_dir: str | Path | None = None,
    session: requests.Session | None = None,
) -> None:
    """Fetch and load the singleton Horizons stage."""
    connection = db.connect(db_path)
    try:
        ingest.setup(connection)
        setup(connection)
        destination = raw_path(external_dir)
        completed = "" in db.completed_product_ids(connection, STAGE)
        if completed and destination.is_file():
            return
        if not destination.is_file():
            fetch(connection, destination, session=session)
        with connection:
            parse_and_load(connection, destination)
            db.mark_completed(connection, STAGE, "")
        log_coverage(connection)
    finally:
        connection.close()
