"""Testable data preparation for the ingest diagnostic notebook."""

from __future__ import annotations

import json
import pickle
import random
import sqlite3
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from voyager_flyby import config

CLOSEST_APPROACH = datetime(1980, 11, 12, 23, 46, tzinfo=UTC)
DEFAULT_SAMPLE_SIZE = 16
DEFAULT_RANDOM_SEED = 1980

METADATA_COLUMNS = (
    "product_id",
    "image_id",
    "target_name",
    "instrument_name",
    "filter_name",
    "image_time",
    "exposure_duration",
    "scan_mode_id",
    "gain_mode_id",
    "edit_mode_id",
    "pvl_json",
    "image_lines",
    "image_line_samples",
    "is_hand_flagged_bad",
    "is_saturn_target",
    "has_image_time",
    "is_expected_shape",
    "is_used",
)
_COUNT_COLUMNS = frozenset(("target_name", "filter_name", "instrument_name"))


@dataclass(frozen=True, slots=True)
class CategoryCount:
    """One category and its number of metadata rows."""

    value: str | None
    image_count: int


@dataclass(frozen=True, slots=True)
class NullCount:
    """The number of SQL NULL values in one metadata column."""

    column: str
    null_count: int


@dataclass(frozen=True, slots=True)
class ShapeCount:
    """One decoded image shape and its frequency."""

    image_lines: int | None
    image_line_samples: int | None
    image_count: int


@dataclass(frozen=True, slots=True)
class UnexpectedShape:
    """Decoded dimensions alongside the dimensions recorded in the PDS label."""

    product_id: str
    image_lines: int | None
    image_line_samples: int | None
    label_lines: object
    label_line_samples: object


@dataclass(frozen=True, slots=True)
class DailyCount:
    """Number of timestamped images on one UTC calendar day."""

    day: date
    image_count: int


@dataclass(frozen=True, slots=True)
class Thumbnail:
    """A selected metadata row and its safely loaded cached image."""

    product_id: str
    image_time: datetime | None
    image: NDArray[np.generic] | None
    error: str | None = None


@dataclass(frozen=True, slots=True)
class IngestDiagnostics:
    """All data required by the ingest notebook's specified views."""

    message: str | None
    target_counts: tuple[CategoryCount, ...]
    filter_counts: tuple[CategoryCount, ...]
    instrument_counts: tuple[CategoryCount, ...]
    null_counts: tuple[NullCount, ...]
    shape_counts: tuple[ShapeCount, ...]
    unexpected_shapes: tuple[UnexpectedShape, ...]
    daily_counts: tuple[DailyCount, ...]
    random_thumbnails: tuple[Thumbnail, ...]
    closest_approach_thumbnails: tuple[Thumbnail, ...]


def load_ingest_diagnostics(
    connection: sqlite3.Connection,
    *,
    images_dir: Path | None = None,
    sample_size: int = DEFAULT_SAMPLE_SIZE,
    random_seed: int = DEFAULT_RANDOM_SEED,
    closest_approach: datetime = CLOSEST_APPROACH,
) -> IngestDiagnostics:
    """Load every ingest view without failing on absent or incomplete state."""
    if sample_size < 0:
        raise ValueError("sample_size must be non-negative")

    columns = metadata_columns(connection)
    if not columns:
        return _empty_diagnostics(
            "Ingest metadata is not available yet. Run the ingest stage first."
        )
    missing = tuple(column for column in METADATA_COLUMNS if column not in columns)
    if missing:
        return _empty_diagnostics(
            "The image_metadata table is incomplete; missing columns: "
            + ", ".join(missing)
        )

    row_count = int(
        connection.execute("SELECT COUNT(*) FROM image_metadata").fetchone()[0]
    )
    message = (
        "The image_metadata table is empty. Run ingest with source archives "
        "available to populate these diagnostics."
        if row_count == 0
        else None
    )
    cache_dir = config.IMAGES_DIR if images_dir is None else images_dir
    return IngestDiagnostics(
        message=message,
        target_counts=category_counts(connection, "target_name"),
        filter_counts=category_counts(connection, "filter_name"),
        instrument_counts=category_counts(connection, "instrument_name"),
        null_counts=null_counts(connection),
        shape_counts=shape_counts(connection),
        unexpected_shapes=unexpected_shapes(connection),
        daily_counts=daily_counts(connection),
        random_thumbnails=random_thumbnails(
            connection,
            cache_dir,
            limit=sample_size,
            seed=random_seed,
        ),
        closest_approach_thumbnails=closest_approach_thumbnails(
            connection,
            cache_dir,
            limit=sample_size,
            closest_approach=closest_approach,
        ),
    )


def metadata_columns(connection: sqlite3.Connection) -> tuple[str, ...]:
    """Return metadata columns in schema order, or an empty tuple if absent."""
    exists = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'image_metadata'"
    ).fetchone()
    if exists is None:
        return ()
    return tuple(
        row[1] for row in connection.execute("PRAGMA table_info(image_metadata)")
    )


def category_counts(
    connection: sqlite3.Connection, column: str
) -> tuple[CategoryCount, ...]:
    """Count images by one of the three specified categorical columns."""
    if column not in _COUNT_COLUMNS:
        raise ValueError(f"unsupported category column: {column!r}")
    rows = connection.execute(
        f"""
        SELECT {column}, COUNT(*)
        FROM image_metadata
        GROUP BY {column}
        ORDER BY COUNT(*) DESC, {column} IS NULL, {column}
        """
    )
    return tuple(CategoryCount(row[0], int(row[1])) for row in rows)


def null_counts(connection: sqlite3.Connection) -> tuple[NullCount, ...]:
    """Count NULL values for every column currently in image_metadata."""
    counts: list[NullCount] = []
    for column in metadata_columns(connection):
        quoted_column = column.replace('"', '""')
        count = connection.execute(
            f'SELECT COUNT(*) FROM image_metadata WHERE "{quoted_column}" IS NULL'
        ).fetchone()[0]
        counts.append(NullCount(column, int(count)))
    return tuple(counts)


def shape_counts(connection: sqlite3.Connection) -> tuple[ShapeCount, ...]:
    """Count rows by their decoded image dimensions."""
    rows = connection.execute(
        """
        SELECT image_lines, image_line_samples, COUNT(*)
        FROM image_metadata
        GROUP BY image_lines, image_line_samples
        ORDER BY image_lines IS NULL, image_lines,
                 image_line_samples IS NULL, image_line_samples
        """
    )
    return tuple(ShapeCount(row[0], row[1], int(row[2])) for row in rows)


def unexpected_shapes(
    connection: sqlite3.Connection,
    *,
    expected_shape: tuple[int, int] | None = None,
) -> tuple[UnexpectedShape, ...]:
    """Return nonstandard decoded shapes with their label-reported dimensions."""
    expected = (
        config.INGEST_EXPECTED_SHAPE if expected_shape is None else expected_shape
    )
    rows = connection.execute(
        """
        SELECT product_id, image_lines, image_line_samples, pvl_json
        FROM image_metadata
        ORDER BY product_id
        """
    )
    result: list[UnexpectedShape] = []
    for product_id, lines, samples, pvl_json in rows:
        if (lines, samples) == expected:
            continue
        label = _parse_pvl_json(pvl_json)
        result.append(
            UnexpectedShape(
                product_id=product_id,
                image_lines=lines,
                image_line_samples=samples,
                label_lines=_displayable_label_value(label.get("LINES")),
                label_line_samples=_displayable_label_value(label.get("LINE_SAMPLES")),
            )
        )
    return tuple(result)


def daily_counts(connection: sqlite3.Connection) -> tuple[DailyCount, ...]:
    """Count timestamped images per UTC calendar day."""
    rows = connection.execute(
        """
        SELECT date(image_time), COUNT(*)
        FROM image_metadata
        WHERE image_time IS NOT NULL
        GROUP BY date(image_time)
        ORDER BY date(image_time)
        """
    )
    return tuple(DailyCount(date.fromisoformat(row[0]), int(row[1])) for row in rows)


def random_thumbnails(
    connection: sqlite3.Connection,
    images_dir: Path,
    *,
    limit: int = DEFAULT_SAMPLE_SIZE,
    seed: int = DEFAULT_RANDOM_SEED,
) -> tuple[Thumbnail, ...]:
    """Load a reproducible random sample of metadata products."""
    if limit < 0:
        raise ValueError("limit must be non-negative")
    rows = list(
        connection.execute(
            "SELECT product_id, image_time FROM image_metadata ORDER BY product_id"
        )
    )
    selected = random.Random(seed).sample(rows, min(limit, len(rows)))
    return _load_thumbnails(selected, images_dir)


def closest_approach_thumbnails(
    connection: sqlite3.Connection,
    images_dir: Path,
    *,
    limit: int = DEFAULT_SAMPLE_SIZE,
    closest_approach: datetime = CLOSEST_APPROACH,
) -> tuple[Thumbnail, ...]:
    """Load images whose timestamps are closest to Voyager 1's Saturn flyby."""
    if limit < 0:
        raise ValueError("limit must be non-negative")
    reference = _as_utc(closest_approach)
    candidates: list[tuple[str, datetime]] = []
    rows = connection.execute(
        """
        SELECT product_id, image_time
        FROM image_metadata
        WHERE image_time IS NOT NULL
        ORDER BY product_id
        """
    )
    for product_id, image_time in rows:
        parsed_time = _coerce_datetime(image_time)
        if parsed_time is not None:
            candidates.append((product_id, parsed_time))
    candidates.sort(
        key=lambda row: (
            abs((row[1] - reference).total_seconds()),
            row[1],
            row[0],
        )
    )
    return _load_thumbnails(candidates[:limit], images_dir)


def _load_thumbnails(
    rows: list[sqlite3.Row] | list[tuple[str, datetime]],
    images_dir: Path,
) -> tuple[Thumbnail, ...]:
    thumbnails: list[Thumbnail] = []
    for row in rows:
        product_id = str(row[0])
        image_time = _coerce_datetime(row[1])
        path = images_dir / f"{product_id}.pkl"
        try:
            with path.open("rb") as stream:
                image = pickle.load(stream)
            if not isinstance(image, np.ndarray):
                raise TypeError("cached value is not a NumPy array")
        except (
            AttributeError,
            EOFError,
            OSError,
            TypeError,
            ValueError,
            pickle.UnpicklingError,
        ) as error:
            thumbnails.append(
                Thumbnail(
                    product_id,
                    image_time,
                    None,
                    f"Cannot load {path.name}: {error}",
                )
            )
        else:
            thumbnails.append(Thumbnail(product_id, image_time, image))
    return tuple(thumbnails)


def _parse_pvl_json(raw: object) -> dict[str, object]:
    if not isinstance(raw, str):
        return {}
    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _displayable_label_value(value: object) -> object:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return json.dumps(value, sort_keys=True)


def _coerce_datetime(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return _as_utc(value)
    if not isinstance(value, str):
        return None
    text = f"{value[:-1]}+00:00" if value.endswith(("Z", "z")) else value
    try:
        return _as_utc(datetime.fromisoformat(text))
    except ValueError:
        return None


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("closest-approach and image timestamps must be timezone-aware")
    return value.astimezone(UTC)


def _empty_diagnostics(message: str) -> IngestDiagnostics:
    return IngestDiagnostics(
        message=message,
        target_counts=(),
        filter_counts=(),
        instrument_counts=(),
        null_counts=(),
        shape_counts=(),
        unexpected_shapes=(),
        daily_counts=(),
        random_thumbnails=(),
        closest_approach_thumbnails=(),
    )
