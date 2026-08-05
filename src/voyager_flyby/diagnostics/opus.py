"""Testable data helpers for the OPUS geometry diagnostic notebook."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

PLOTTED_FIELDS = (
    ("phase_angle_deg", "phase angle", "degrees"),
    (
        "sub_spacecraft_latitude_deg",
        "sub-spacecraft planetographic latitude",
        "degrees",
    ),
    ("ring_intercept_distance_km", "ring-intercept distance", "km"),
)

EXAMPLE_COLUMNS = (
    "product_id",
    "phase_angle_deg",
    "sub_spacecraft_latitude_deg",
    "sub_spacecraft_longitude_deg",
    "ring_intercept_distance_km",
    "opus_json",
)


@dataclass(frozen=True, slots=True)
class OpusExample:
    """One complete, deterministic OPUS geometry table row."""

    product_id: str
    phase_angle_deg: float | None
    sub_spacecraft_latitude_deg: float | None
    sub_spacecraft_longitude_deg: float | None
    ring_intercept_distance_km: float | None
    opus_json: str


@dataclass(frozen=True, slots=True)
class ExampleReport:
    """Example geometry row or an explanation of why none is available."""

    row: OpusExample | None
    message: str | None = None


@dataclass(frozen=True, slots=True)
class DistributionSeries:
    """Non-NULL values for one requested OPUS geometry distribution."""

    field: str
    label: str
    unit: str
    values: tuple[float, ...]
    null_count: int


@dataclass(frozen=True, slots=True)
class DistributionReport:
    """The three curated geometry series and data-availability context."""

    series: tuple[DistributionSeries, ...]
    row_count: int
    message: str | None = None


@dataclass(frozen=True, slots=True)
class CoverageReport:
    """Metadata coverage by corresponding OPUS geometry rows."""

    with_geometry: int
    without_geometry: int
    message: str | None = None

    @property
    def total(self) -> int:
        """Return the total number of ingested metadata rows."""
        return self.with_geometry + self.without_geometry


def example_geometry(connection: sqlite3.Connection) -> ExampleReport:
    """Return the first OPUS row by product ID for reproducible inspection."""
    missing = _missing_columns(connection, "opus_geometry", set(EXAMPLE_COLUMNS))
    if missing is not None:
        return ExampleReport(None, missing)
    row = connection.execute(
        f"""
        SELECT {", ".join(EXAMPLE_COLUMNS)}
        FROM opus_geometry
        ORDER BY product_id
        LIMIT 1
        """
    ).fetchone()
    if row is None:
        return ExampleReport(None, "No OPUS geometry rows are available.")
    return ExampleReport(
        OpusExample(
            product_id=row["product_id"],
            phase_angle_deg=row["phase_angle_deg"],
            sub_spacecraft_latitude_deg=row["sub_spacecraft_latitude_deg"],
            sub_spacecraft_longitude_deg=row["sub_spacecraft_longitude_deg"],
            ring_intercept_distance_km=row["ring_intercept_distance_km"],
            opus_json=row["opus_json"],
        )
    )


def geometry_distributions(connection: sqlite3.Connection) -> DistributionReport:
    """Return the three required OPUS geometry series, omitting SQL NULLs."""
    fields = {field for field, _label, _unit in PLOTTED_FIELDS}
    missing = _missing_columns(connection, "opus_geometry", {"product_id", *fields})
    if missing is not None:
        return DistributionReport((), 0, missing)
    rows = connection.execute(
        f"""
        SELECT product_id, {", ".join(field for field, _label, _unit in PLOTTED_FIELDS)}
        FROM opus_geometry
        ORDER BY product_id
        """
    ).fetchall()
    series = tuple(
        DistributionSeries(
            field=field,
            label=label,
            unit=unit,
            values=tuple(float(row[field]) for row in rows if row[field] is not None),
            null_count=sum(row[field] is None for row in rows),
        )
        for field, label, unit in PLOTTED_FIELDS
    )
    notices: list[str] = []
    if not rows:
        notices.append("No OPUS geometry rows are available for distributions.")
    null_total = sum(item.null_count for item in series)
    if rows and null_total:
        notices.append(f"{null_total} NULL geometry value(s) are omitted from plots.")
    if rows and not any(item.values for item in series):
        notices.append("No plotted geometry fields contain numeric values.")
    return DistributionReport(series, len(rows), " ".join(notices) or None)


def join_coverage(connection: sqlite3.Connection) -> CoverageReport:
    """Count metadata products with and without a matching OPUS geometry row."""
    metadata_missing = _missing_columns(connection, "image_metadata", {"product_id"})
    if metadata_missing is not None:
        return CoverageReport(0, 0, metadata_missing)
    metadata_count = connection.execute(
        "SELECT COUNT(*) FROM image_metadata"
    ).fetchone()[0]
    geometry_missing = _missing_columns(connection, "opus_geometry", {"product_id"})
    if geometry_missing is not None:
        message = (
            "No image metadata rows are available for OPUS coverage."
            if metadata_count == 0
            else f"{geometry_missing} No metadata rows can be matched."
        )
        return CoverageReport(0, metadata_count, message)

    row = connection.execute(
        """
        SELECT
          SUM(CASE WHEN opus_geometry.product_id IS NOT NULL THEN 1 ELSE 0 END),
          SUM(CASE WHEN opus_geometry.product_id IS NULL THEN 1 ELSE 0 END)
        FROM image_metadata
        LEFT JOIN opus_geometry USING (product_id)
        """
    ).fetchone()
    with_geometry = int(row[0] or 0)
    without_geometry = int(row[1] or 0)
    message = (
        "No image metadata rows are available for OPUS coverage."
        if metadata_count == 0
        else None
    )
    return CoverageReport(with_geometry, without_geometry, message)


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
        return f"OPUS diagnostics are unavailable because {table_name} is missing."
    available = {
        row["name"] for row in connection.execute(f"PRAGMA table_info({table_name})")
    }
    missing = sorted(required - available)
    if missing:
        return (
            f"OPUS diagnostics are unavailable because {table_name} lacks: "
            + ", ".join(missing)
        )
    return None
