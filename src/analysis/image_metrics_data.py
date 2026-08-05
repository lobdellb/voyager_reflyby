"""Read-only data and image helpers for normalization and CoG notebooks."""

from __future__ import annotations

import math
import pickle
import random
import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

from voyager_flyby import config

SAMPLE_SEED = 19801112
NORMALIZE_SAMPLE_SIZE = 6
COG_SAMPLE_SIZE = 12
COG_MARKER_RADIUS_PX = 10


@dataclass(frozen=True)
class NormalizationSample:
    """Thresholds and timestamp for one normalization example."""

    product_id: str
    image_time: datetime | None
    p01: float
    p99: float


@dataclass(frozen=True)
class CogSample:
    """A valid center-of-gravity row selected for an overlay."""

    product_id: str
    image_time: datetime
    cog_row: float
    cog_col: float


@dataclass(frozen=True)
class NormalizationDiagnostics:
    """Threshold timelines and deterministic examples."""

    available: bool
    message: str
    metadata_available: bool
    thresholds_available: bool
    threshold_rows: tuple[dict[str, Any], ...]
    samples: tuple[NormalizationSample, ...]


@dataclass(frozen=True)
class CogNotebookDiagnostics:
    """Valid raw CoG diagnostics and deterministic timeline samples."""

    available: bool
    message: str
    metadata_available: bool
    cog_available: bool
    cog_rows: tuple[dict[str, Any], ...]
    timeline_rows: tuple[dict[str, Any], ...]
    null_diagnostic_count: int
    samples: tuple[CogSample, ...]


def open_readonly_database(
    db_path: str | Path | None = None,
) -> tuple[sqlite3.Connection | None, str]:
    """Open an existing pipeline database without creating or mutating it."""

    path = Path(config.DB_PATH if db_path is None else db_path)
    if not path.is_file():
        return None, f"Database not found at {path}. Run the pipeline stage first."

    try:
        connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only = ON")
    except sqlite3.Error as exc:
        return None, f"Could not open {path} read-only: {exc}"
    return connection, ""


def load_normalization_diagnostics(
    connection: sqlite3.Connection,
    *,
    sample_size: int = NORMALIZE_SAMPLE_SIZE,
    seed: int = SAMPLE_SEED,
) -> NormalizationDiagnostics:
    """Load normalization thresholds without materializing rescaled images."""

    metadata_available = _table_exists(connection, "image_metadata")
    thresholds_available = _table_exists(connection, "histogram_norm")
    if not thresholds_available:
        return NormalizationDiagnostics(
            available=False,
            message="histogram_norm is missing; run the normalize stage.",
            metadata_available=metadata_available,
            thresholds_available=False,
            threshold_rows=(),
            samples=(),
        )

    if metadata_available:
        raw_rows = _select_dicts(
            connection,
            """
            SELECT norm.product_id, metadata.image_time, norm.p01, norm.p99
            FROM histogram_norm AS norm
            LEFT JOIN image_metadata AS metadata USING (product_id)
            ORDER BY metadata.image_time, norm.product_id
            """,
        )
    else:
        raw_rows = _select_dicts(
            connection,
            """
            SELECT product_id, NULL AS image_time, p01, p99
            FROM histogram_norm
            ORDER BY product_id
            """,
        )

    threshold_rows: list[dict[str, Any]] = []
    samples: list[NormalizationSample] = []
    for row in raw_rows:
        image_time = _optional_utc_datetime(row["image_time"])
        p01 = float(row["p01"])
        p99 = float(row["p99"])
        threshold_rows.append(
            {
                "product_id": str(row["product_id"]),
                "image_time": image_time,
                "p01": p01,
                "p99": p99,
                "threshold_range": p99 - p01,
            }
        )
        samples.append(
            NormalizationSample(
                product_id=str(row["product_id"]),
                image_time=image_time,
                p01=p01,
                p99=p99,
            )
        )

    if not threshold_rows:
        message = "histogram_norm exists but contains no thresholds yet."
    elif not metadata_available:
        message = (
            f"Loaded {len(threshold_rows):,} threshold row(s), but image_metadata "
            "is missing so timelines have no timestamps."
        )
    else:
        timestamped = sum(row["image_time"] is not None for row in threshold_rows)
        message = (
            f"Loaded {len(threshold_rows):,} threshold row(s); {timestamped:,} "
            "have image timestamps."
        )

    return NormalizationDiagnostics(
        available=bool(threshold_rows),
        message=message,
        metadata_available=metadata_available,
        thresholds_available=True,
        threshold_rows=tuple(threshold_rows),
        samples=deterministic_random_sample(samples, sample_size, seed),
    )


def load_cog_diagnostics(
    connection: sqlite3.Connection,
    *,
    sample_size: int = COG_SAMPLE_SIZE,
) -> CogNotebookDiagnostics:
    """Load complete finite CoG rows and count unusable diagnostic rows."""

    metadata_available = _table_exists(connection, "image_metadata")
    cog_available = _table_exists(connection, "image_cog")
    if not cog_available:
        return CogNotebookDiagnostics(
            available=False,
            message="image_cog is missing; run the cog stage.",
            metadata_available=metadata_available,
            cog_available=False,
            cog_rows=(),
            timeline_rows=(),
            null_diagnostic_count=0,
            samples=(),
        )

    if metadata_available:
        raw_rows = _select_dicts(
            connection,
            """
            SELECT cog.product_id, metadata.image_time, cog.cog_row, cog.cog_col,
                   cog.cog_spread_px, cog.cog_edge_dist_px
            FROM image_cog AS cog
            LEFT JOIN image_metadata AS metadata USING (product_id)
            ORDER BY metadata.image_time, cog.product_id
            """,
        )
    else:
        raw_rows = _select_dicts(
            connection,
            """
            SELECT product_id, NULL AS image_time, cog_row, cog_col,
                   cog_spread_px, cog_edge_dist_px
            FROM image_cog
            ORDER BY product_id
            """,
        )

    valid_rows: list[dict[str, Any]] = []
    null_diagnostic_count = 0
    metric_columns = (
        "cog_row",
        "cog_col",
        "cog_spread_px",
        "cog_edge_dist_px",
    )
    for row in raw_rows:
        metrics = tuple(row[column] for column in metric_columns)
        if any(value is None for value in metrics) or not all(
            math.isfinite(float(value)) for value in metrics
        ):
            null_diagnostic_count += 1
            continue
        valid_rows.append(
            {
                "product_id": str(row["product_id"]),
                "image_time": _optional_utc_datetime(row["image_time"]),
                **{column: float(row[column]) for column in metric_columns},
            }
        )

    timeline_rows = [row for row in valid_rows if row["image_time"] is not None]
    sample_rows = select_time_samples(timeline_rows, sample_size)
    samples = tuple(
        CogSample(
            product_id=row["product_id"],
            image_time=row["image_time"],
            cog_row=row["cog_row"],
            cog_col=row["cog_col"],
        )
        for row in sample_rows
    )

    if not raw_rows:
        message = "image_cog exists but contains no diagnostic rows yet."
    elif not valid_rows:
        message = (
            f"All {len(raw_rows):,} CoG row(s) contain NULL or non-finite "
            "diagnostics; there is nothing to plot."
        )
    else:
        message = (
            f"Loaded {len(valid_rows):,} complete finite CoG row(s); "
            f"{null_diagnostic_count:,} unusable row(s) are omitted from plots."
        )
        if not metadata_available:
            message += " image_metadata is missing, so timelines are unavailable."

    return CogNotebookDiagnostics(
        available=bool(valid_rows),
        message=message,
        metadata_available=metadata_available,
        cog_available=True,
        cog_rows=tuple(valid_rows),
        timeline_rows=tuple(timeline_rows),
        null_diagnostic_count=null_diagnostic_count,
        samples=samples,
    )


def rescale_image(image: np.ndarray, p01: float, p99: float) -> np.ndarray:
    """Apply stored thresholds on demand and return a grayscale uint8 image.

    A zero, negative, or non-finite threshold span produces a deterministic
    black image. The measured thresholds remain untouched in SQLite and in the
    diagnostic timeline.
    """

    array = np.asarray(image)
    if array.ndim != 2:
        raise ValueError(f"expected a 2-D image, got shape {array.shape}")
    low = float(p01)
    high = float(p99)
    span = high - low
    if not math.isfinite(low) or not math.isfinite(high) or span <= 0.0:
        return np.zeros(array.shape, dtype=np.uint8)
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        scaled = np.clip((array.astype(np.float64) - low) / span, 0.0, 1.0)
    return np.nan_to_num(scaled * 255.0, nan=0.0, posinf=255.0, neginf=0.0).astype(
        np.uint8
    )


def deterministic_random_sample(
    rows: Sequence[NormalizationSample], sample_size: int, seed: int = SAMPLE_SEED
) -> tuple[NormalizationSample, ...]:
    """Select a reproducible bounded sample, returning small inputs unchanged."""

    if sample_size <= 0 or not rows:
        return ()
    ordered = sorted(rows, key=lambda row: row.product_id)
    if len(ordered) <= sample_size:
        return tuple(ordered)
    selected = random.Random(seed).sample(ordered, sample_size)
    return tuple(sorted(selected, key=lambda row: row.product_id))


def select_time_samples(
    rows: Sequence[Mapping[str, Any]], sample_size: int
) -> tuple[Mapping[str, Any], ...]:
    """Select evenly spaced rows across the timeline, including both ends."""

    if sample_size <= 0 or not rows:
        return ()
    ordered = sorted(rows, key=lambda row: (row["image_time"], row["product_id"]))
    if len(ordered) <= sample_size:
        return tuple(ordered)
    if sample_size == 1:
        return (ordered[len(ordered) // 2],)
    last = len(ordered) - 1
    indices = [round(index * last / (sample_size - 1)) for index in range(sample_size)]
    return tuple(ordered[index] for index in indices)


def load_normalization_pair(
    sample: NormalizationSample,
    *,
    images_dir: str | Path | None = None,
    max_size: tuple[int, int] = (280, 280),
) -> tuple[Image.Image | None, Image.Image | None, str | None]:
    """Load one source and make raw/rescaled thumbnails only for this call."""

    array, error = _load_image_array(sample.product_id, images_dir)
    if array is None:
        return None, None, error
    raw = np.nan_to_num(
        np.clip(array.astype(np.float64), 0.0, 255.0),
        nan=0.0,
        posinf=255.0,
        neginf=0.0,
    ).astype(np.uint8)
    raw_image = Image.fromarray(raw, mode="L")
    rescaled_image = Image.fromarray(
        rescale_image(array, sample.p01, sample.p99), mode="L"
    )
    raw_image.thumbnail(max_size)
    rescaled_image.thumbnail(max_size)
    return raw_image, rescaled_image, None


def load_cog_overlay(
    sample: CogSample,
    *,
    images_dir: str | Path | None = None,
    max_size: tuple[int, int] = (260, 260),
) -> tuple[Image.Image | None, str | None]:
    """Rescale a source locally and draw its stored CoG at row/column coordinates."""

    array, error = _load_image_array(sample.product_id, images_dir)
    if array is None:
        return None, error
    margin = config.NORMALIZE_BORDER_MARGIN_PX
    roi = array[margin:-margin, margin:-margin] if margin else array
    if roi.size == 0:
        return None, f"Configured border margin leaves no ROI for {sample.product_id}."
    try:
        p01, p99 = np.percentile(roi, config.NORMALIZE_PERCENTILES)
    except (IndexError, TypeError, ValueError) as exc:
        return None, f"Could not rescale {sample.product_id}: {exc}"
    base = Image.fromarray(rescale_image(array, float(p01), float(p99)), mode="L")
    overlay = draw_cog_overlay(base, sample.cog_row, sample.cog_col)
    overlay.thumbnail(max_size)
    return overlay, None


def draw_cog_overlay(
    image: Image.Image,
    cog_row: float,
    cog_col: float,
    *,
    radius: int = COG_MARKER_RADIUS_PX,
) -> Image.Image:
    """Draw a red CoG dot using x=column and y=row on a copied RGB image."""

    if radius < 0:
        raise ValueError("overlay radius must be non-negative")
    if not math.isfinite(float(cog_row)) or not math.isfinite(float(cog_col)):
        raise ValueError("overlay coordinates must be finite")
    result = image.convert("RGB")
    draw = ImageDraw.Draw(result)
    x = float(cog_col)
    y = float(cog_row)
    if radius == 0:
        draw.point((round(x), round(y)), fill=(255, 0, 0))
    else:
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=(255, 0, 0))
    return result


def _load_image_array(
    product_id: str, images_dir: str | Path | None
) -> tuple[np.ndarray | None, str | None]:
    root = Path(config.IMAGES_DIR if images_dir is None else images_dir)
    path = root / f"{product_id}.pkl"
    if not path.is_file():
        return None, f"Missing cached image: {path}"
    try:
        with path.open("rb") as stream:
            array = np.asarray(pickle.load(stream))
    except (OSError, pickle.PickleError, EOFError, ValueError, TypeError) as exc:
        return None, f"Could not read {path}: {exc}"
    if array.ndim != 2 or array.size == 0:
        return None, f"Expected a non-empty 2-D image in {path}; got {array.shape}"
    return array, None


def _table_exists(connection: sqlite3.Connection, table_name: str) -> bool:
    row = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def _select_dicts(
    connection: sqlite3.Connection, query: str, parameters: Sequence[Any] = ()
) -> list[dict[str, Any]]:
    cursor = connection.execute(query, tuple(parameters))
    columns = tuple(description[0] for description in cursor.description or ())
    return [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]


def _optional_utc_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError as exc:
            raise ValueError(f"image_time is not an ISO datetime: {value!r}") from exc
    else:
        raise ValueError(f"image_time is not a datetime: {value!r}")
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("image_time must include a UTC offset")
    return parsed.astimezone(UTC)


__all__ = [
    "COG_MARKER_RADIUS_PX",
    "COG_SAMPLE_SIZE",
    "CogNotebookDiagnostics",
    "CogSample",
    "NORMALIZE_SAMPLE_SIZE",
    "NormalizationDiagnostics",
    "NormalizationSample",
    "SAMPLE_SEED",
    "deterministic_random_sample",
    "draw_cog_overlay",
    "load_cog_diagnostics",
    "load_cog_overlay",
    "load_normalization_diagnostics",
    "load_normalization_pair",
    "open_readonly_database",
    "rescale_image",
    "select_time_samples",
]
