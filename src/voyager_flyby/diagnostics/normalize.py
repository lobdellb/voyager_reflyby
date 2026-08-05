"""Testable data helpers for the normalization diagnostic notebook."""

from __future__ import annotations

import math
import pickle
import random
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from voyager_flyby import config
from voyager_flyby.image_ops import rescale_float

DEFAULT_EXAMPLE_COUNT = 6
DEFAULT_RANDOM_SEED = 1980


@dataclass(frozen=True, slots=True)
class ThresholdPoint:
    """One dated, QC-used normalization result."""

    product_id: str
    image_time: datetime
    p01: float
    p99: float

    @property
    def dynamic_range(self) -> float:
        """Return the measured high-minus-low percentile range."""
        return self.p99 - self.p01


@dataclass(frozen=True, slots=True)
class TimelineReport:
    """Normalization timeline rows and omitted-data context."""

    rows: tuple[ThresholdPoint, ...]
    undated_count: int
    incomplete_threshold_count: int
    message: str | None = None


@dataclass(frozen=True, slots=True)
class NormalizationExample:
    """One sampled raw/rescaled image comparison with its thresholds."""

    product_id: str
    image_time: datetime
    p01: float
    p99: float
    raw_image: NDArray[np.float32] | None
    rescaled_image: NDArray[np.float32] | None
    load_error: str | None = None


@dataclass(frozen=True, slots=True)
class ExampleReport:
    """Deterministically sampled normalization comparisons."""

    rows: tuple[NormalizationExample, ...]
    message: str | None = None


def normalization_timeline(connection: sqlite3.Connection) -> TimelineReport:
    """Return p99 and dynamic-range inputs ordered by UTC time and product ID."""
    candidates, undated, incomplete, message = _threshold_candidates(connection)
    return TimelineReport(candidates, undated, incomplete, message)


def sample_normalization_examples(
    connection: sqlite3.Connection,
    *,
    images_dir: Path | None = None,
    limit: int = DEFAULT_EXAMPLE_COUNT,
    seed: int = DEFAULT_RANDOM_SEED,
) -> ExampleReport:
    """Load raw/rescaled images for a deterministic subset of timeline rows."""
    if limit < 0:
        raise ValueError("example limit must be non-negative")
    candidates, _undated, _incomplete, candidate_message = _threshold_candidates(
        connection
    )
    selected = random.Random(seed).sample(candidates, min(limit, len(candidates)))
    selected.sort(key=lambda row: (row.image_time, row.product_id))
    root = config.IMAGES_DIR if images_dir is None else images_dir
    examples: list[NormalizationExample] = []
    load_failures = 0
    for point in selected:
        path = root / f"{point.product_id}.pkl"
        try:
            with path.open("rb") as stream:
                raw_image = np.asarray(pickle.load(stream), dtype=np.float32)
            rescaled_image = rescale_float(raw_image, point.p01, point.p99)
            load_error = None
        except Exception as error:
            raw_image = None
            rescaled_image = None
            load_error = f"Cannot load {path.name}: {error}"
            load_failures += 1
        examples.append(
            NormalizationExample(
                product_id=point.product_id,
                image_time=point.image_time,
                p01=point.p01,
                p99=point.p99,
                raw_image=raw_image,
                rescaled_image=rescaled_image,
                load_error=load_error,
            )
        )

    notices = [candidate_message] if candidate_message else []
    if load_failures:
        notices.append(f"{load_failures} sampled image(s) could not be loaded.")
    return ExampleReport(tuple(examples), " ".join(notices) or None)


def _threshold_candidates(
    connection: sqlite3.Connection,
) -> tuple[tuple[ThresholdPoint, ...], int, int, str | None]:
    missing = _schema_message(connection)
    if missing is not None:
        return (), 0, 0, missing
    rows = connection.execute(
        """
        SELECT image_metadata.product_id, image_metadata.image_time,
               histogram_norm.p01, histogram_norm.p99
        FROM image_metadata
        JOIN histogram_norm USING (product_id)
        WHERE image_metadata.is_used = 1
        ORDER BY image_metadata.image_time, image_metadata.product_id
        """
    ).fetchall()
    candidates: list[ThresholdPoint] = []
    undated = 0
    incomplete = 0
    for row in rows:
        image_time = _coerce_datetime(row["image_time"])
        if image_time is None:
            undated += 1
            continue
        thresholds = _coerce_thresholds(row["p01"], row["p99"])
        if thresholds is None:
            incomplete += 1
            continue
        candidates.append(
            ThresholdPoint(
                product_id=row["product_id"],
                image_time=image_time,
                p01=thresholds[0],
                p99=thresholds[1],
            )
        )
    candidates.sort(key=lambda row: (row.image_time, row.product_id))
    notices: list[str] = []
    if not rows:
        notices.append("No QC-used normalized image rows are available.")
    if undated:
        notices.append(f"{undated} normalized row(s) have no valid image time.")
    if incomplete:
        notices.append(
            f"{incomplete} normalized row(s) have incomplete percentile thresholds."
        )
    return tuple(candidates), undated, incomplete, " ".join(notices) or None


def _schema_message(connection: sqlite3.Connection) -> str | None:
    requirements = {
        "image_metadata": {"product_id", "image_time", "is_used"},
        "histogram_norm": {"product_id", "p01", "p99"},
    }
    for table_name, required in requirements.items():
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            (table_name,),
        ).fetchone()
        if exists is None:
            return (
                "Normalization diagnostics are unavailable because "
                f"{table_name} is missing."
            )
        available = {
            row["name"]
            for row in connection.execute(f"PRAGMA table_info({table_name})")
        }
        missing = sorted(required - available)
        if missing:
            return (
                "Normalization diagnostics are unavailable because "
                f"{table_name} lacks: " + ", ".join(missing)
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


def _coerce_thresholds(low: object, high: object) -> tuple[float, float] | None:
    try:
        p01 = float(low)
        p99 = float(high)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(p01) or not math.isfinite(p99):
        return None
    return p01, p99
