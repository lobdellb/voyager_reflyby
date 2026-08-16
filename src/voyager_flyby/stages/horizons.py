"""JPL Horizons Saturn-relative state-vector stage."""

from __future__ import annotations

import csv
import io
import logging
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import requests

from voyager_flyby import config
from voyager_flyby.db import completed_product_ids, connect, mark_complete, transaction
from voyager_flyby.files import atomic_open
from voyager_flyby.pipeline import RunStats
from voyager_flyby.stages.ingest import ensure_schema as ensure_ingest_schema

LOGGER = logging.getLogger(__name__)


class HorizonsStage:
    name = "horizons"

    def __init__(
        self,
        *,
        external_dir: Path = config.EXTERNAL_DIR,
        session: requests.Session | None = None,
        url: str = config.HORIZONS_API_URL,
        retries: int = config.HTTP_RETRIES,
    ) -> None:
        self.external_dir = Path(external_dir)
        self.session = session or requests.Session()
        self.url = url
        self.retries = retries

    @property
    def raw_path(self) -> Path:
        return self.external_dir / "horizons/state.txt"

    def setup(self, connection: sqlite3.Connection) -> None:
        ensure_ingest_schema(connection)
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
        connection.commit()

    def run(self, connection: sqlite3.Connection) -> RunStats:
        self.setup(connection)
        done = "" in completed_product_ids(connection, self.name)
        if done and self.raw_path.is_file():
            return RunStats(processed=0, skipped=1)

        if self.raw_path.is_file():
            raw_text = self.raw_path.read_text(encoding="utf-8")
        else:
            start, stop = image_time_range(connection)
            raw_text = self._fetch(start, stop)
            with atomic_open(self.raw_path, "w", encoding="utf-8") as handle:
                handle.write(raw_text)
        rows = parse_vectors(raw_text)
        with transaction(connection):
            connection.execute("DELETE FROM horizons_state")
            connection.executemany(
                """
                INSERT INTO horizons_state (
                    time, x_km, y_km, z_km, vx_km_s, vy_km_s, vz_km_s
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
            mark_complete(connection, self.name, "")
        log_coverage(connection)
        return RunStats(processed=1, skipped=0)

    def _fetch(self, start: datetime, stop: datetime) -> str:
        params = request_params(start, stop)
        last_error: requests.RequestException | None = None
        for _attempt in range(self.retries):
            try:
                response = self.session.get(
                    self.url,
                    params=params,
                    timeout=config.HTTP_TIMEOUT_SECONDS,
                )
                response.raise_for_status()
                if "$$SOE" not in response.text or "$$EOE" not in response.text:
                    raise ValueError(
                        f"Horizons response has no vector table: {response.text[:500]}"
                    )
                return response.text
            except requests.RequestException as error:
                last_error = error
        if last_error is not None:
            raise last_error
        raise RuntimeError("Horizons retries must be at least one")


def image_time_range(
    connection: sqlite3.Connection,
) -> tuple[datetime, datetime]:
    rows = connection.execute(
        """
        SELECT image_time
        FROM image_metadata
        WHERE image_time IS NOT NULL
        ORDER BY image_time
        """
    ).fetchall()
    if not rows:
        raise ValueError("cannot fetch Horizons state without image timestamps")
    pad = timedelta(days=config.HORIZONS_PAD_DAYS)
    return rows[0]["image_time"] - pad, rows[-1]["image_time"] + pad


def request_params(start: datetime, stop: datetime) -> dict[str, str]:
    def quote_time(value: datetime) -> str:
        utc = value.astimezone(UTC)
        return f"'{utc:%Y-%m-%d %H:%M:%S}'"

    return {
        "format": "text",
        "COMMAND": f"'{config.HORIZONS_TARGET_ID}'",
        "OBJ_DATA": "NO",
        "MAKE_EPHEM": "YES",
        "EPHEM_TYPE": "VECTORS",
        "CENTER": f"'500@{config.HORIZONS_CENTER_ID}'",
        "START_TIME": quote_time(start),
        "STOP_TIME": quote_time(stop),
        "STEP_SIZE": f"'{config.HORIZONS_CADENCE_MINUTES} min'",
        "OUT_UNITS": "KM-S",
        "VEC_TABLE": "2",
        "CSV_FORMAT": "YES",
        "TIME_TYPE": "UT",
        "TIME_DIGITS": "SECONDS",
    }


def parse_vectors(
    raw_text: str,
) -> list[tuple[datetime, float, float, float, float, float, float]]:
    try:
        table = raw_text.split("$$SOE", 1)[1].split("$$EOE", 1)[0]
    except IndexError as error:
        raise ValueError("Horizons response has no complete vector table") from error
    rows: list[tuple[datetime, float, float, float, float, float, float]] = []
    for values in csv.reader(io.StringIO(table.strip())):
        if not values or all(not value.strip() for value in values):
            continue
        cleaned = [value.strip() for value in values]
        if cleaned and cleaned[-1] == "":
            cleaned.pop()
        if len(cleaned) != 8:
            raise ValueError(f"unexpected Horizons vector row: {values!r}")
        timestamp = _parse_calendar_time(cleaned[1])
        numbers = tuple(float(value) for value in cleaned[2:])
        rows.append((timestamp, *numbers))
    if not rows:
        raise ValueError("Horizons vector table is empty")
    return rows


def log_coverage(connection: sqlite3.Connection) -> None:
    limits = connection.execute(
        "SELECT time FROM horizons_state ORDER BY time"
    ).fetchall()
    if not limits:
        return
    start = limits[0]["time"]
    end = limits[-1]["time"]
    null_count = connection.execute(
        "SELECT COUNT(*) FROM image_metadata WHERE image_time IS NULL"
    ).fetchone()[0]
    outside = connection.execute(
        """
        SELECT COUNT(*) AS count,
               MIN(image_time) AS first_time,
               MAX(image_time) AS last_time
        FROM image_metadata
        WHERE image_time IS NOT NULL
          AND (image_time < ? OR image_time > ?)
        """,
        (start, end),
    ).fetchone()
    if null_count:
        LOGGER.warning("%d image rows have NULL time and are uncheckable", null_count)
    if outside["count"]:
        LOGGER.warning(
            "%d image timestamps outside Horizons coverage [%s, %s]; "
            "uncovered span [%s, %s]",
            outside["count"],
            start,
            end,
            outside["first_time"],
            outside["last_time"],
        )


def run(
    *,
    db_path: Path = config.DB_PATH,
    external_dir: Path = config.EXTERNAL_DIR,
) -> RunStats:
    connection = connect(db_path)
    try:
        return HorizonsStage(external_dir=external_dir).run(connection)
    finally:
        connection.close()


def _parse_calendar_time(value: str) -> datetime:
    if not value.startswith("A.D. "):
        raise ValueError(f"unsupported Horizons calendar time {value!r}")
    parsed = datetime.strptime(value.removeprefix("A.D. "), "%Y-%b-%d %H:%M:%S.%f")
    return parsed.replace(tzinfo=UTC)
