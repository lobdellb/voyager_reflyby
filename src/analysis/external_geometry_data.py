"""Read-only data helpers for the OPUS and Horizons diagnostics."""

from __future__ import annotations

import math
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from voyager_flyby import config

OPUS_COLUMNS = (
    "product_id",
    "phase_angle_deg",
    "sub_spacecraft_latitude_deg",
    "sub_spacecraft_longitude_deg",
    "ring_intercept_distance_km",
)


@dataclass(frozen=True)
class OpusDiagnostics:
    """Data needed to display geometry values and OPUS match coverage."""

    available: bool
    message: str
    metadata_available: bool
    geometry_available: bool
    metadata_count: int
    geometry_count: int
    example_row: dict[str, Any] | None
    geometry_rows: tuple[dict[str, Any], ...]
    coverage_counts: tuple[dict[str, Any], ...]


@dataclass(frozen=True)
class HorizonsDiagnostics:
    """State-vector magnitudes and image-time coverage classifications."""

    available: bool
    message: str
    metadata_available: bool
    state_available: bool
    state_rows: tuple[dict[str, Any], ...]
    image_time_rows: tuple[dict[str, Any], ...]
    coverage_start: datetime | None
    coverage_end: datetime | None
    null_image_time_count: int


def open_readonly_database(
    db_path: str | Path | None = None,
) -> tuple[sqlite3.Connection | None, str]:
    """Open the existing pipeline database without creating or mutating it."""

    path = Path(config.DB_PATH if db_path is None else db_path)
    if not path.is_file():
        return None, f"Database not found at {path}. Run the pipeline stage first."

    try:
        connection = sqlite3.connect(
            f"{path.resolve().as_uri()}?mode=ro",
            uri=True,
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only = ON")
    except sqlite3.Error as exc:
        return None, f"Could not open {path} read-only: {exc}"
    return connection, ""


def load_opus_diagnostics(connection: sqlite3.Connection) -> OpusDiagnostics:
    """Load every specified OPUS view without changing database state."""

    metadata_available = _table_exists(connection, "image_metadata")
    geometry_available = _table_exists(connection, "opus_geometry")
    metadata_count = _table_count(connection, "image_metadata")
    geometry_count = _table_count(connection, "opus_geometry")

    geometry_rows: tuple[dict[str, Any], ...] = ()
    if geometry_available:
        geometry_rows = tuple(
            _select_dicts(
                connection,
                f"""
                SELECT {", ".join(OPUS_COLUMNS)}
                FROM opus_geometry
                ORDER BY product_id
                """,
            )
        )

    example_row: dict[str, Any] | None = None
    if geometry_rows:
        example_row = _select_dicts(
            connection,
            """
            SELECT product_id, phase_angle_deg, sub_spacecraft_latitude_deg,
                   sub_spacecraft_longitude_deg, ring_intercept_distance_km,
                   opus_json
            FROM opus_geometry
            ORDER BY product_id
            LIMIT 1
            """,
        )[0]
    coverage_counts: tuple[dict[str, Any], ...] = ()
    if metadata_available:
        if geometry_available:
            matched = int(
                connection.execute(
                    """
                    SELECT COUNT(*)
                    FROM image_metadata AS metadata
                    INNER JOIN opus_geometry AS opus
                        ON opus.product_id = metadata.product_id
                    """
                ).fetchone()[0]
            )
        else:
            matched = 0
        coverage_counts = (
            {"match_status": "With OPUS match", "image_count": matched},
            {
                "match_status": "Without OPUS match",
                "image_count": metadata_count - matched,
            },
        )

    messages: list[str] = []
    if not metadata_available:
        messages.append("image_metadata is missing, so match coverage is unavailable")
    elif metadata_count == 0:
        messages.append("image_metadata contains no images")
    if not geometry_available:
        messages.append("opus_geometry is missing; run the OPUS stage")
    elif geometry_count == 0:
        messages.append("opus_geometry contains no rows")
    if not messages:
        messages.append(
            f"Loaded {geometry_count:,} OPUS row(s) for {metadata_count:,} image(s)"
        )

    return OpusDiagnostics(
        available=metadata_available or geometry_available,
        message="; ".join(messages) + ".",
        metadata_available=metadata_available,
        geometry_available=geometry_available,
        metadata_count=metadata_count,
        geometry_count=geometry_count,
        example_row=example_row,
        geometry_rows=geometry_rows,
        coverage_counts=coverage_counts,
    )


def load_horizons_diagnostics(
    connection: sqlite3.Connection,
) -> HorizonsDiagnostics:
    """Load trajectory magnitudes and classify image timestamps by coverage."""

    metadata_available = _table_exists(connection, "image_metadata")
    state_available = _table_exists(connection, "horizons_state")
    state_rows: tuple[dict[str, Any], ...] = ()
    coverage_start: datetime | None = None
    coverage_end: datetime | None = None

    if state_available:
        raw_states = _select_dicts(
            connection,
            """
            SELECT time, x_km, y_km, z_km, vx_km_s, vy_km_s, vz_km_s
            FROM horizons_state
            ORDER BY time
            """,
        )
        enriched_states: list[dict[str, Any]] = []
        for row in raw_states:
            time = _as_utc_datetime(row["time"], "horizons_state.time")
            enriched_states.append(
                {
                    **row,
                    "time": time,
                    "distance_km": vector_magnitude(
                        row["x_km"], row["y_km"], row["z_km"]
                    ),
                    "speed_km_s": vector_magnitude(
                        row["vx_km_s"], row["vy_km_s"], row["vz_km_s"]
                    ),
                }
            )
        state_rows = tuple(enriched_states)
        if state_rows:
            coverage_start = state_rows[0]["time"]
            coverage_end = state_rows[-1]["time"]

    image_time_rows: list[dict[str, Any]] = []
    null_image_time_count = 0
    if metadata_available:
        metadata_rows = _select_dicts(
            connection,
            """
            SELECT product_id, image_time
            FROM image_metadata
            ORDER BY product_id
            """,
        )
        for row in metadata_rows:
            if row["image_time"] is None:
                null_image_time_count += 1
                continue
            image_time = _as_utc_datetime(
                row["image_time"], "image_metadata.image_time"
            )
            if coverage_start is None or coverage_end is None:
                status = "No Horizons coverage"
            elif coverage_start <= image_time <= coverage_end:
                status = "Inside Horizons range"
            else:
                status = "Outside Horizons range"
            image_time_rows.append(
                {
                    "product_id": str(row["product_id"]),
                    "image_time": image_time,
                    "coverage_status": status,
                }
            )

    messages: list[str] = []
    if not state_available:
        messages.append("horizons_state is missing; run the Horizons stage")
    elif not state_rows:
        messages.append("horizons_state contains no vectors")
    if not metadata_available:
        messages.append(
            "image_metadata is missing, so timestamp coverage is unavailable"
        )
    if not messages:
        outside = sum(
            row["coverage_status"] == "Outside Horizons range"
            for row in image_time_rows
        )
        messages.append(
            f"Loaded {len(state_rows):,} vector(s); {outside:,} timestamped image(s) "
            f"fall outside coverage and {null_image_time_count:,} have no timestamp"
        )

    return HorizonsDiagnostics(
        available=bool(state_rows),
        message="; ".join(messages) + ".",
        metadata_available=metadata_available,
        state_available=state_available,
        state_rows=state_rows,
        image_time_rows=tuple(image_time_rows),
        coverage_start=coverage_start,
        coverage_end=coverage_end,
        null_image_time_count=null_image_time_count,
    )


def vector_magnitude(x: float, y: float, z: float) -> float:
    """Return a stable Euclidean magnitude for one three-component vector."""

    return math.hypot(float(x), float(y), float(z))


def _table_exists(connection: sqlite3.Connection, table_name: str) -> bool:
    row = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def _table_count(connection: sqlite3.Connection, table_name: str) -> int:
    if not _table_exists(connection, table_name):
        return 0
    if table_name not in {"image_metadata", "opus_geometry"}:
        raise ValueError(f"unsupported count table: {table_name}")
    return int(connection.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0])


def _select_dicts(
    connection: sqlite3.Connection, query: str, parameters: Sequence[Any] = ()
) -> list[dict[str, Any]]:
    cursor = connection.execute(query, tuple(parameters))
    columns = tuple(description[0] for description in cursor.description or ())
    return [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]


def _as_utc_datetime(value: Any, context: str) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError as exc:
            raise ValueError(f"{context} is not an ISO datetime: {value!r}") from exc
    else:
        raise ValueError(f"{context} is not a datetime: {value!r}")
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{context} must include a UTC offset")
    return parsed.astimezone(UTC)
