"""Fetch, cache, and load Voyager state vectors from JPL Horizons."""

from __future__ import annotations

import csv
import logging
import math
import os
import re
import sqlite3
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import requests

from voyager_flyby import config, db, pipeline

STAGE = "horizons"
HORIZONS_API_URL = "https://ssd.jpl.nasa.gov/api/horizons.api"
REQUEST_TIMEOUT_SECONDS = (10.0, 60.0)

LOGGER = logging.getLogger(__name__)
RequestGet = Callable[..., Any]


class HorizonsError(RuntimeError):
    """Raised when a Horizons request or cached vector table is unusable."""


@dataclass(frozen=True)
class StateVector:
    """One UTC-tagged Cartesian position and velocity row in KM-S units."""

    time: datetime
    x_km: float
    y_km: float
    z_km: float
    vx_km_s: float
    vy_km_s: float
    vz_km_s: float


@dataclass(frozen=True)
class CoverageReport:
    """Image-time coverage measured against the loaded Horizons interval."""

    coverage_start: datetime
    coverage_end: datetime
    checked_count: int
    null_time_count: int
    out_of_range_count: int
    out_of_range_start: datetime | None
    out_of_range_end: datetime | None

    @property
    def inside_count(self) -> int:
        """Return the count of checkable image times inside loaded coverage."""
        return self.checked_count - self.out_of_range_count


def setup_schema(connection: sqlite3.Connection) -> None:
    """Create the Horizons time-series table, idempotently."""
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


def request_window(
    connection: sqlite3.Connection,
    *,
    pad_days: float | None = None,
) -> tuple[datetime, datetime]:
    """Return the padded min/max window from non-NULL ingested image times."""
    try:
        rows = connection.execute(
            """
            SELECT image_time
            FROM image_metadata
            WHERE image_time IS NOT NULL
            """
        ).fetchall()
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc).lower():
            raise
        raise HorizonsError(
            "cannot run Horizons before ingest creates image_metadata"
        ) from exc

    if not rows:
        raise HorizonsError(
            "cannot request Horizons vectors: image_metadata has no usable "
            "non-NULL image_time values"
        )

    times = tuple(
        _as_utc(row["image_time"], context="image_metadata.image_time") for row in rows
    )
    configured_padding = config.HORIZONS_PAD_DAYS if pad_days is None else pad_days
    if configured_padding < 0:
        raise HorizonsError("Horizons padding days must be non-negative")
    padding = timedelta(days=configured_padding)
    return min(times) - padding, max(times) + padding


def cache_path(external_dir: str | Path | None = None) -> Path:
    """Return the durable raw Horizons response path."""
    root = Path(config.EXTERNAL_DIR if external_dir is None else external_dir)
    return root / "horizons" / "state.txt"


def request_params(start: datetime, stop: datetime) -> dict[str, str]:
    """Build the verified Horizons API parameters for one vector request."""
    start_utc = _as_utc(start, context="Horizons request start")
    stop_utc = _as_utc(stop, context="Horizons request stop")
    if stop_utc <= start_utc:
        raise HorizonsError("Horizons request stop must be after its start")
    cadence = config.HORIZONS_CADENCE_MINUTES
    if cadence <= 0:
        raise HorizonsError("Horizons cadence minutes must be positive")
    return {
        "format": "text",
        "COMMAND": f"'{config.HORIZONS_TARGET_ID}'",
        "CENTER": f"'500@{config.HORIZONS_CENTER_ID}'",
        "MAKE_EPHEM": "'YES'",
        "EPHEM_TYPE": "'VECTORS'",
        "START_TIME": f"'{_format_request_time(start_utc)}'",
        "STOP_TIME": f"'{_format_request_time(stop_utc)}'",
        "STEP_SIZE": f"'{cadence} min'",
        "OUT_UNITS": "'KM-S'",
        "TIME_TYPE": "'UT'",
        "CSV_FORMAT": "'YES'",
        "VEC_TABLE": "'2'",
        "VEC_LABELS": "'YES'",
        "OBJ_DATA": "'NO'",
    }


def fetch(
    start: datetime,
    stop: datetime,
    *,
    external_dir: str | Path | None = None,
    request_get: RequestGet | None = None,
    timeout: tuple[float, float] = REQUEST_TIMEOUT_SECONDS,
    api_url: str = HORIZONS_API_URL,
) -> Path:
    """Fetch and atomically cache one Horizons response, unless it exists."""
    path = cache_path(external_dir)
    if path.is_file():
        return path

    get = requests.get if request_get is None else request_get
    try:
        response = get(
            api_url,
            params=request_params(start, stop),
            timeout=timeout,
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        raise HorizonsError(f"Horizons request failed at {api_url}: {exc}") from exc

    try:
        raw = response.text
    except (AttributeError, UnicodeError) as exc:
        raise HorizonsError(
            f"Horizons returned an unreadable text response at {api_url}: {exc}"
        ) from exc
    try:
        parse_response(raw)
    except HorizonsError as exc:
        raise HorizonsError(f"Horizons returned an invalid response: {exc}") from exc
    _atomic_write_text(path, raw)
    return path


def parse_response(response: str | bytes | bytearray) -> tuple[StateVector, ...]:
    """Parse a Horizons CSV vector block and validate its KM-S/UT contract."""
    if isinstance(response, (bytes, bytearray)):
        try:
            raw = bytes(response).decode("utf-8")
        except UnicodeDecodeError as exc:
            raise HorizonsError(
                f"cached Horizons response is not UTF-8: {exc}"
            ) from exc
    elif isinstance(response, str):
        raw = response
    else:
        raise HorizonsError(
            "cached Horizons response must be text or bytes, not "
            f"{type(response).__name__}"
        )

    if re.search(r"^\s*Output units\s*:\s*KM-S\s*$", raw, re.MULTILINE) is None:
        raise HorizonsError("Horizons response does not declare KM-S output units")
    if "Calendar Date (UT " not in raw and "Calendar Date (UTC" not in raw:
        raise HorizonsError("Horizons response does not declare UT calendar times")

    lines = raw.splitlines()
    starts = [index for index, line in enumerate(lines) if line.strip() == "$$SOE"]
    ends = [index for index, line in enumerate(lines) if line.strip() == "$$EOE"]
    if len(starts) != 1 or len(ends) != 1 or ends[0] <= starts[0]:
        raise HorizonsError(
            "Horizons response must contain exactly one ordered $$SOE/$$EOE block"
        )

    vectors: list[StateVector] = []
    for line_number, line in enumerate(
        lines[starts[0] + 1 : ends[0]], start=starts[0] + 2
    ):
        if not line.strip():
            continue
        try:
            fields = next(csv.reader([line], skipinitialspace=True))
        except csv.Error as exc:
            raise HorizonsError(
                f"malformed Horizons CSV at line {line_number}: {exc}"
            ) from exc
        while fields and not fields[-1].strip():
            fields.pop()
        if len(fields) != 8:
            raise HorizonsError(
                f"Horizons vector line {line_number} has {len(fields)} fields; "
                "expected 8"
            )
        try:
            float(fields[0])  # Validate the Julian date even though it is not stored.
            time = _parse_calendar_time(fields[1])
            numbers = tuple(float(value) for value in fields[2:])
        except ValueError as exc:
            raise HorizonsError(
                f"malformed Horizons vector at line {line_number}: {exc}"
            ) from exc
        if not all(math.isfinite(value) for value in numbers):
            raise HorizonsError(
                f"Horizons vector at line {line_number} contains a non-finite value"
            )
        vectors.append(StateVector(time, *numbers))

    if not vectors:
        raise HorizonsError("Horizons vector block is empty")
    if any(
        right.time <= left.time
        for left, right in zip(vectors, vectors[1:], strict=False)
    ):
        raise HorizonsError("Horizons vector times are not strictly increasing")
    return tuple(vectors)


def parse_and_load(
    *,
    connection: sqlite3.Connection,
    external_dir: str | Path | None = None,
    logger: logging.Logger = LOGGER,
) -> CoverageReport:
    """Replace the loaded series and singleton marker in one transaction."""
    path = cache_path(external_dir)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise HorizonsError(f"cannot read Horizons cache at {path}: {exc}") from exc
    vectors = parse_response(raw)

    with connection:
        connection.execute("DELETE FROM horizons_state")
        connection.executemany(
            """
            INSERT INTO horizons_state (
                time, x_km, y_km, z_km, vx_km_s, vy_km_s, vz_km_s
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                (
                    vector.time,
                    vector.x_km,
                    vector.y_km,
                    vector.z_km,
                    vector.vx_km_s,
                    vector.vy_km_s,
                    vector.vz_km_s,
                )
                for vector in vectors
            ),
        )
        db.record_completion(connection, STAGE)

    return audit_coverage(connection, logger=logger)


def audit_coverage(
    connection: sqlite3.Connection,
    *,
    logger: logging.Logger = LOGGER,
) -> CoverageReport:
    """Report image times outside the loaded range without failing the stage."""
    bounds = connection.execute(
        "SELECT time FROM horizons_state ORDER BY time"
    ).fetchall()
    if not bounds:
        raise HorizonsError("cannot audit coverage: horizons_state is empty")
    coverage_start = _as_utc(bounds[0]["time"], context="horizons_state.time")
    coverage_end = _as_utc(bounds[-1]["time"], context="horizons_state.time")

    try:
        metadata_rows = connection.execute(
            "SELECT image_time FROM image_metadata"
        ).fetchall()
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc).lower():
            raise
        raise HorizonsError(
            "cannot audit Horizons coverage before ingest creates image_metadata"
        ) from exc

    image_times = [
        _as_utc(row["image_time"], context="image_metadata.image_time")
        for row in metadata_rows
        if row["image_time"] is not None
    ]
    null_count = len(metadata_rows) - len(image_times)
    outside = sorted(
        time for time in image_times if time < coverage_start or time > coverage_end
    )
    outside_start = outside[0] if outside else None
    outside_end = outside[-1] if outside else None

    if null_count:
        logger.warning(
            "Horizons coverage cannot check %d image row(s) with NULL image_time",
            null_count,
        )
    if outside:
        logger.warning(
            "Horizons coverage excludes %d image row(s), spanning %s to %s; "
            "loaded coverage is %s to %s",
            len(outside),
            outside_start.isoformat(),
            outside_end.isoformat(),
            coverage_start.isoformat(),
            coverage_end.isoformat(),
        )

    return CoverageReport(
        coverage_start=coverage_start,
        coverage_end=coverage_end,
        checked_count=len(image_times),
        null_time_count=null_count,
        out_of_range_count=len(outside),
        out_of_range_start=outside_start,
        out_of_range_end=outside_end,
    )


def run(
    *,
    external_dir: str | Path | None = None,
    connection: sqlite3.Connection | None = None,
    db_path: str | Path | None = None,
    request_get: RequestGet | None = None,
    timeout: tuple[float, float] = REQUEST_TIMEOUT_SECONDS,
    api_url: str = HORIZONS_API_URL,
    logger: logging.Logger = LOGGER,
) -> tuple[str, ...]:
    """Fetch and load the pending singleton Horizons stage."""
    owns_connection = connection is None
    if connection is None:
        connection = db.connect(db_path)
    try:
        setup_schema(connection)
        pending = pipeline.pending_inputs(
            connection,
            STAGE,
            None,
            artifact_exists=lambda _key: cache_path(external_dir).is_file(),
        )
        if not pending:
            return ()
        start, stop = request_window(connection)
        fetch(
            start,
            stop,
            external_dir=external_dir,
            request_get=request_get,
            timeout=timeout,
            api_url=api_url,
        )
        parse_and_load(
            connection=connection,
            external_dir=external_dir,
            logger=logger,
        )
        return pending
    finally:
        if owns_connection:
            connection.close()


def _as_utc(value: datetime, *, context: str) -> datetime:
    if not isinstance(value, datetime):
        raise HorizonsError(f"{context} is not a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise HorizonsError(f"{context} must be timezone-aware")
    return value.astimezone(UTC)


def _format_request_time(value: datetime) -> str:
    rendered = value.strftime("%Y-%m-%d %H:%M:%S.%f")
    return rendered.rstrip("0").rstrip(".")


def _parse_calendar_time(value: str) -> datetime:
    cleaned = value.strip()
    for pattern in ("A.D. %Y-%b-%d %H:%M:%S.%f", "A.D. %Y-%b-%d %H:%M:%S"):
        try:
            return datetime.strptime(cleaned, pattern).replace(tzinfo=UTC)
        except ValueError:
            pass
    raise ValueError(f"invalid UT calendar timestamp {cleaned!r}")


def _atomic_write_text(path: Path, raw: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            prefix=f".{path.name}.",
            suffix=".tmp",
            dir=path.parent,
            delete=False,
        ) as output:
            temporary_path = Path(output.name)
            output.write(raw)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary_path, path)
        temporary_path = None
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
