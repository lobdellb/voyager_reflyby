"""Fetch and load JPL Horizons state vectors."""

from __future__ import annotations

import csv
import logging
import math
import os
import re
import sqlite3
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import requests

from voyager_flyby import config
from voyager_flyby.db import mark_stage_complete, transaction
from voyager_flyby.pipeline import BaseStage

LOGGER = logging.getLogger(__name__)
HORIZONS_API_URL = "https://ssd.jpl.nasa.gov/api/horizons.api"
HTTP_TIMEOUT_SECONDS = 30

HORIZONS_STATE_SCHEMA = """
CREATE TABLE IF NOT EXISTS horizons_state (
  time       TIMESTAMP PRIMARY KEY,
  x_km       REAL NOT NULL,
  y_km       REAL NOT NULL,
  z_km       REAL NOT NULL,
  vx_km_s    REAL NOT NULL,
  vy_km_s    REAL NOT NULL,
  vz_km_s    REAL NOT NULL
)
"""

_CALENDAR_TIME = re.compile(
    r"^(?:A\.D\.\s+)?"
    r"(?P<year>\d{4})-(?P<month>[A-Za-z]{3})-(?P<day>\d{2})\s+"
    r"(?P<hour>\d{2}):(?P<minute>\d{2}):(?P<second>\d{2})"
    r"(?:\.(?P<fraction>\d+))?$"
)
_MONTHS = {
    "JAN": 1,
    "FEB": 2,
    "MAR": 3,
    "APR": 4,
    "MAY": 5,
    "JUN": 6,
    "JUL": 7,
    "AUG": 8,
    "SEP": 9,
    "OCT": 10,
    "NOV": 11,
    "DEC": 12,
}


class HorizonsError(RuntimeError):
    """Raised when Horizons data cannot be fetched or parsed safely."""


@dataclass(frozen=True, slots=True)
class VectorSample:
    """One UTC Cartesian state vector in kilometers and seconds."""

    time: datetime
    x_km: float
    y_km: float
    z_km: float
    vx_km_s: float
    vy_km_s: float
    vz_km_s: float


@dataclass(frozen=True, slots=True)
class CoverageReport:
    """Image-time coverage relative to the loaded vector interval."""

    coverage_start: datetime
    coverage_end: datetime
    null_time_count: int
    out_of_range_count: int
    out_of_range_start: datetime | None
    out_of_range_end: datetime | None


class HorizonsStage(BaseStage):
    """Stage-scoped fetch and load of Voyager state relative to Saturn."""

    name = "horizons"
    depends_on = ("ingest",)
    stage_scoped = True

    def __init__(self, *, raw_path: Path | None = None) -> None:
        self.raw_path = (
            config.EXTERNAL_DIR / "horizons/state.txt" if raw_path is None else raw_path
        )

    def setup(self, connection: sqlite3.Connection) -> None:
        """Create the time-keyed state table."""
        connection.execute(HORIZONS_STATE_SCHEMA)

    def artifact_is_present(
        self, connection: sqlite3.Connection, product_id: str
    ) -> bool:
        """Require the raw response even when stage state says complete."""
        del connection, product_id
        return self.raw_path.is_file()

    def process(
        self, connection: sqlite3.Connection, product_ids: Sequence[str]
    ) -> None:
        """Fetch when needed, replace loaded vectors, and mark the stage done."""
        del product_ids
        start, stop = query_window(connection)
        if self.raw_path.is_file():
            try:
                raw = self.raw_path.read_text(encoding="utf-8")
            except OSError as error:
                raise HorizonsError(
                    f"cannot read cached Horizons response {self.raw_path}: {error}"
                ) from error
        else:
            raw = _fetch_raw_response(start, stop)
            # Validate before caching so an API error cannot poison resumability.
            parse_vector_response(raw)
            _atomic_write_text(self.raw_path, raw)

        samples = parse_vector_response(raw)
        with transaction(connection):
            connection.execute("DELETE FROM horizons_state")
            connection.executemany(
                """
                INSERT INTO horizons_state (
                  time, x_km, y_km, z_km, vx_km_s, vy_km_s, vz_km_s
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(time) DO UPDATE SET
                  x_km = excluded.x_km,
                  y_km = excluded.y_km,
                  z_km = excluded.z_km,
                  vx_km_s = excluded.vx_km_s,
                  vy_km_s = excluded.vy_km_s,
                  vz_km_s = excluded.vz_km_s
                """,
                (
                    (
                        sample.time,
                        sample.x_km,
                        sample.y_km,
                        sample.z_km,
                        sample.vx_km_s,
                        sample.vy_km_s,
                        sample.vz_km_s,
                    )
                    for sample in samples
                ),
            )
            report = coverage_report(connection)
            mark_stage_complete(connection, self.name)
        _log_coverage(report)


def query_window(connection: sqlite3.Connection) -> tuple[datetime, datetime]:
    """Return the padded UTC range of non-NULL ingested image times."""
    first = connection.execute(
        """
        SELECT image_time FROM image_metadata
        WHERE image_time IS NOT NULL
        ORDER BY image_time ASC
        LIMIT 1
        """
    ).fetchone()
    last = connection.execute(
        """
        SELECT image_time FROM image_metadata
        WHERE image_time IS NOT NULL
        ORDER BY image_time DESC
        LIMIT 1
        """
    ).fetchone()
    if first is None or last is None:
        raise HorizonsError("cannot query Horizons: no dated images are available")
    padding = timedelta(days=config.HORIZONS_PAD_DAYS)
    return (
        first["image_time"].astimezone(UTC) - padding,
        last["image_time"].astimezone(UTC) + padding,
    )


def parse_vector_response(raw: str) -> tuple[VectorSample, ...]:
    """Parse a CSV Horizons vector block into validated UTC samples."""
    lines = raw.splitlines()
    start_markers = [
        index for index, line in enumerate(lines) if line.strip() == "$$SOE"
    ]
    end_markers = [index for index, line in enumerate(lines) if line.strip() == "$$EOE"]
    if len(start_markers) != 1 or len(end_markers) != 1:
        raise HorizonsError("Horizons response must contain one $$SOE/$$EOE block")
    start_index = start_markers[0]
    end_index = end_markers[0]
    if end_index <= start_index:
        raise HorizonsError("Horizons response has an invalid vector-table block")

    samples: list[VectorSample] = []
    for line_number, line in enumerate(
        lines[start_index + 1 : end_index], start=start_index + 2
    ):
        if not line.strip():
            continue
        fields = [field.strip() for field in next(csv.reader([line]))]
        while fields and not fields[-1]:
            fields.pop()
        if len(fields) != 8:
            raise HorizonsError(
                f"malformed Horizons vector row at line {line_number}: "
                f"expected 8 fields, got {len(fields)}"
            )
        _finite_float(fields[0], line_number, "Julian date")
        time = _parse_calendar_time(fields[1], line_number)
        values = tuple(
            _finite_float(value, line_number, name)
            for value, name in zip(
                fields[2:],
                ("x", "y", "z", "vx", "vy", "vz"),
                strict=True,
            )
        )
        sample = VectorSample(time, *values)
        if samples and sample.time <= samples[-1].time:
            raise HorizonsError(
                "Horizons vector times must be unique and strictly increasing"
            )
        samples.append(sample)
    if not samples:
        raise HorizonsError("Horizons response contains no vector samples")
    return tuple(samples)


def coverage_report(connection: sqlite3.Connection) -> CoverageReport:
    """Measure NULL and out-of-range image times separately."""
    first = connection.execute(
        "SELECT time FROM horizons_state ORDER BY time ASC LIMIT 1"
    ).fetchone()
    last = connection.execute(
        "SELECT time FROM horizons_state ORDER BY time DESC LIMIT 1"
    ).fetchone()
    if first is None or last is None:
        raise HorizonsError("cannot report coverage without Horizons vectors")
    coverage_start = first["time"]
    coverage_end = last["time"]
    null_time_count = connection.execute(
        "SELECT COUNT(*) FROM image_metadata WHERE image_time IS NULL"
    ).fetchone()[0]
    outside = connection.execute(
        """
        SELECT image_time FROM image_metadata
        WHERE image_time IS NOT NULL
          AND (image_time < ? OR image_time > ?)
        ORDER BY image_time
        """,
        (coverage_start, coverage_end),
    ).fetchall()
    return CoverageReport(
        coverage_start=coverage_start,
        coverage_end=coverage_end,
        null_time_count=null_time_count,
        out_of_range_count=len(outside),
        out_of_range_start=outside[0]["image_time"] if outside else None,
        out_of_range_end=outside[-1]["image_time"] if outside else None,
    )


def _query_parameters(start: datetime, stop: datetime) -> dict[str, str]:
    def quoted_time(value: datetime) -> str:
        return f"'{value.astimezone(UTC).strftime('%Y-%m-%d %H:%M:%S')}'"

    return {
        "format": "text",
        "COMMAND": f"'{config.HORIZONS_TARGET_ID}'",
        "OBJ_DATA": "NO",
        "MAKE_EPHEM": "YES",
        "EPHEM_TYPE": "VECTORS",
        "CENTER": f"'500@{config.HORIZONS_CENTER_ID}'",
        "START_TIME": quoted_time(start),
        "STOP_TIME": quoted_time(stop),
        "STEP_SIZE": f"'{config.HORIZONS_CADENCE_MINUTES} min'",
        "TIME_DIGITS": "SECONDS",
        "TIME_TYPE": "UT",
        "CAL_TYPE": "GREGORIAN",
        "OUT_UNITS": "KM-S",
        "VEC_TABLE": "2",
        "VEC_LABELS": "NO",
        "CSV_FORMAT": "YES",
    }


def _fetch_raw_response(start: datetime, stop: datetime) -> str:
    try:
        response = requests.get(
            HORIZONS_API_URL,
            params=_query_parameters(start, stop),
            timeout=HTTP_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
    except requests.RequestException as error:
        raise HorizonsError(f"Horizons request failed: {error}") from error
    return response.text


def _parse_calendar_time(value: str, line_number: int) -> datetime:
    match = _CALENDAR_TIME.fullmatch(value)
    if match is None:
        raise HorizonsError(
            f"invalid Horizons calendar time at line {line_number}: {value!r}"
        )
    try:
        month = _MONTHS[match.group("month").upper()]
        fraction = match.group("fraction") or ""
        microsecond = int((fraction + "000000")[:6])
        return datetime(
            int(match.group("year")),
            month,
            int(match.group("day")),
            int(match.group("hour")),
            int(match.group("minute")),
            int(match.group("second")),
            microsecond,
            tzinfo=UTC,
        )
    except (KeyError, ValueError) as error:
        raise HorizonsError(
            f"invalid Horizons calendar time at line {line_number}: {value!r}"
        ) from error


def _finite_float(value: str, line_number: int, field: str) -> float:
    try:
        parsed = float(value)
    except ValueError as error:
        raise HorizonsError(
            f"invalid Horizons {field} at line {line_number}: {value!r}"
        ) from error
    if not math.isfinite(parsed):
        raise HorizonsError(
            f"non-finite Horizons {field} at line {line_number}: {value!r}"
        )
    return parsed


def _atomic_write_text(path: Path, raw: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as stream:
            temporary_path = Path(stream.name)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_path, path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def _log_coverage(report: CoverageReport) -> None:
    if report.null_time_count:
        LOGGER.warning(
            "%d image row(s) have NULL image_time and cannot be coverage-checked",
            report.null_time_count,
        )
    if report.out_of_range_count:
        LOGGER.warning(
            "%d dated image row(s) are outside Horizons coverage %s to %s; "
            "out-of-range span %s to %s",
            report.out_of_range_count,
            report.coverage_start.isoformat(),
            report.coverage_end.isoformat(),
            report.out_of_range_start.isoformat()
            if report.out_of_range_start
            else "unknown",
            report.out_of_range_end.isoformat()
            if report.out_of_range_end
            else "unknown",
        )
