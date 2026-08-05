"""Testable data preparation for the Horizons diagnostic notebook."""

from __future__ import annotations

import math
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime

HORIZONS_COLUMNS = (
    "time",
    "x_km",
    "y_km",
    "z_km",
    "vx_km_s",
    "vy_km_s",
    "vz_km_s",
)


@dataclass(frozen=True, slots=True)
class TrajectoryPoint:
    """One Saturn-centered state vector and its derived magnitudes."""

    time: datetime
    x_km: float
    y_km: float
    z_km: float
    vx_km_s: float
    vy_km_s: float
    vz_km_s: float
    distance_km: float
    speed_km_s: float


@dataclass(frozen=True, slots=True)
class TrajectoryReport:
    """Ordered trajectory samples or an explanation of unavailable data."""

    points: tuple[TrajectoryPoint, ...]
    message: str | None = None


@dataclass(frozen=True, slots=True)
class ImageTimeMarker:
    """One dated image classified against the loaded Horizons interval."""

    product_id: str
    image_time: datetime
    in_range: bool


@dataclass(frozen=True, slots=True)
class CoverageOverlay:
    """Horizons time range and deterministic image-time rug markers."""

    coverage_start: datetime | None
    coverage_end: datetime | None
    markers: tuple[ImageTimeMarker, ...]
    null_time_count: int
    message: str | None = None

    @property
    def out_of_range_count(self) -> int:
        """Return the number of dated image markers outside coverage."""
        return sum(not marker.in_range for marker in self.markers)


@dataclass(frozen=True, slots=True)
class HorizonsDiagnostics:
    """All data required by the four specified Horizons notebook views."""

    trajectory: TrajectoryReport
    coverage: CoverageOverlay


def load_horizons_diagnostics(
    connection: sqlite3.Connection,
) -> HorizonsDiagnostics:
    """Load trajectory and coverage data without assuming stages are complete."""
    return HorizonsDiagnostics(
        trajectory=trajectory_report(connection),
        coverage=coverage_overlay(connection),
    )


def trajectory_report(connection: sqlite3.Connection) -> TrajectoryReport:
    """Return state vectors ordered by time with distance and speed magnitudes."""
    missing = _missing_columns(
        connection,
        "horizons_state",
        set(HORIZONS_COLUMNS),
    )
    if missing is not None:
        return TrajectoryReport((), missing)

    rows = connection.execute(
        f"""
        SELECT {", ".join(HORIZONS_COLUMNS)}
        FROM horizons_state
        ORDER BY time
        """
    )
    points: list[TrajectoryPoint] = []
    incomplete_count = 0
    for row in rows:
        time = _coerce_datetime(row["time"])
        components = tuple(row[column] for column in HORIZONS_COLUMNS[1:])
        if time is None or any(component is None for component in components):
            incomplete_count += 1
            continue
        x, y, z, vx, vy, vz = (float(component) for component in components)
        points.append(
            TrajectoryPoint(
                time=time,
                x_km=x,
                y_km=y,
                z_km=z,
                vx_km_s=vx,
                vy_km_s=vy,
                vz_km_s=vz,
                distance_km=math.sqrt(x * x + y * y + z * z),
                speed_km_s=math.sqrt(vx * vx + vy * vy + vz * vz),
            )
        )

    notices: list[str] = []
    if not points and not incomplete_count:
        notices.append("No Horizons state vectors are available.")
    if incomplete_count:
        notices.append(
            f"{incomplete_count} incomplete Horizons vector row(s) were omitted."
        )
    return TrajectoryReport(tuple(points), " ".join(notices) or None)


def coverage_overlay(connection: sqlite3.Connection) -> CoverageOverlay:
    """Classify image timestamps against the inclusive Horizons time range."""
    horizons_missing = _missing_columns(connection, "horizons_state", {"time"})
    if horizons_missing is not None:
        return CoverageOverlay(None, None, (), 0, horizons_missing)

    coverage_times = [
        parsed
        for row in connection.execute("SELECT time FROM horizons_state ORDER BY time")
        if (parsed := _coerce_datetime(row["time"])) is not None
    ]
    if not coverage_times:
        return CoverageOverlay(
            None,
            None,
            (),
            0,
            "No Horizons state vectors are available for image-time coverage.",
        )
    coverage_start = coverage_times[0]
    coverage_end = coverage_times[-1]

    metadata_missing = _missing_columns(
        connection,
        "image_metadata",
        {"product_id", "image_time"},
    )
    if metadata_missing is not None:
        return CoverageOverlay(
            coverage_start,
            coverage_end,
            (),
            0,
            metadata_missing,
        )

    markers: list[ImageTimeMarker] = []
    null_time_count = 0
    invalid_time_count = 0
    metadata_rows = connection.execute(
        """
        SELECT product_id, image_time
        FROM image_metadata
        ORDER BY image_time, product_id
        """
    ).fetchall()
    for row in metadata_rows:
        if row["image_time"] is None:
            null_time_count += 1
            continue
        image_time = _coerce_datetime(row["image_time"])
        if image_time is None:
            invalid_time_count += 1
            continue
        markers.append(
            ImageTimeMarker(
                product_id=row["product_id"],
                image_time=image_time,
                in_range=coverage_start <= image_time <= coverage_end,
            )
        )
    markers.sort(key=lambda marker: (marker.image_time, marker.product_id))

    notices: list[str] = []
    if not metadata_rows:
        notices.append("No image metadata rows are available for coverage.")
    if null_time_count:
        notices.append(
            f"{null_time_count} image row(s) have NULL image_time and cannot be "
            "plotted."
        )
    if invalid_time_count:
        notices.append(
            f"{invalid_time_count} image row(s) have invalid timestamps and were "
            "omitted."
        )
    outside = sum(not marker.in_range for marker in markers)
    if outside:
        notices.append(f"{outside} dated image row(s) fall outside Horizons coverage.")
    return CoverageOverlay(
        coverage_start,
        coverage_end,
        tuple(markers),
        null_time_count,
        " ".join(notices) or None,
    )


def _missing_columns(
    connection: sqlite3.Connection,
    table_name: str,
    required: set[str],
) -> str | None:
    table = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    if table is None:
        return f"Horizons diagnostics are unavailable because {table_name} is missing."
    available = {
        row["name"] for row in connection.execute(f"PRAGMA table_info({table_name})")
    }
    missing = sorted(required - available)
    if missing:
        return (
            f"Horizons diagnostics are unavailable because {table_name} lacks: "
            + ", ".join(missing)
        )
    return None


def _coerce_datetime(value: object) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        text = f"{value[:-1]}+00:00" if value.endswith(("Z", "z")) else value
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(UTC)
