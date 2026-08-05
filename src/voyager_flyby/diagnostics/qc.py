"""Testable data helpers for the quality-control diagnostic notebook."""

from __future__ import annotations

import pickle
import random
import sqlite3
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from voyager_flyby import config

REASON_LABELS = (
    ("hand_flagged_bad", "hand flagged"),
    ("not_saturn", "not Saturn"),
    ("missing_image_time", "missing image time"),
    ("unexpected_shape", "unexpected shape"),
)


@dataclass(frozen=True, slots=True)
class ReasonCount:
    """Number of fully evaluated rows excluded for one reason."""

    reason: str
    label: str
    count: int


@dataclass(frozen=True, slots=True)
class ExclusionReport:
    """Individual and overlapping QC exclusion counts."""

    counts: tuple[ReasonCount, ...]
    evaluated_count: int
    pending_count: int
    overlapping_count: int
    message: str | None = None


@dataclass(frozen=True, slots=True)
class DailyUsage:
    """Used and unused image counts for one UTC day."""

    day: date
    used: int
    unused: int


@dataclass(frozen=True, slots=True)
class TimelineReport:
    """Daily QC decisions and rows that cannot appear on the timeline."""

    rows: tuple[DailyUsage, ...]
    null_time_count: int
    pending_count: int
    message: str | None = None


@dataclass(frozen=True, slots=True)
class ExcludedThumbnail:
    """One sampled excluded product, its reasons, and optional image data."""

    product_id: str
    reasons: tuple[str, ...]
    image: NDArray[np.float32] | None
    load_error: str | None = None


@dataclass(frozen=True, slots=True)
class ThumbnailReport:
    """Deterministically sampled excluded-image thumbnails."""

    rows: tuple[ExcludedThumbnail, ...]
    message: str | None = None


def exclusion_report(connection: sqlite3.Connection) -> ExclusionReport:
    """Count each exclusion predicate and rows failing multiple predicates."""
    missing = _missing_columns(
        connection,
        {
            "is_hand_flagged_bad",
            "is_saturn_target",
            "has_image_time",
            "is_expected_shape",
        },
    )
    if missing is not None:
        return ExclusionReport((), 0, 0, 0, missing)

    rows = connection.execute(
        """
        SELECT is_hand_flagged_bad, is_saturn_target,
               has_image_time, is_expected_shape
        FROM image_metadata
        """
    ).fetchall()
    totals = {key: 0 for key, _label in REASON_LABELS}
    evaluated = 0
    pending = 0
    overlapping = 0
    for row in rows:
        values = tuple(row[index] for index in range(4))
        if any(value not in (0, 1) for value in values):
            pending += 1
            continue
        evaluated += 1
        reasons = _reason_keys(*values)
        for reason in reasons:
            totals[reason] += 1
        overlapping += len(reasons) > 1

    counts = tuple(
        ReasonCount(reason, label, totals[reason]) for reason, label in REASON_LABELS
    )
    message = _summary_message(
        empty=not rows,
        pending=pending,
        empty_text="No image metadata rows are available for QC diagnostics.",
        pending_text="image row(s) do not yet have complete QC reason flags.",
    )
    return ExclusionReport(counts, evaluated, pending, overlapping, message)


def usage_timeline(connection: sqlite3.Connection) -> TimelineReport:
    """Aggregate used and unused QC decisions by UTC image day."""
    missing = _missing_columns(connection, {"image_time", "is_used"})
    if missing is not None:
        return TimelineReport((), 0, 0, missing)

    rows = connection.execute(
        "SELECT image_time, is_used FROM image_metadata"
    ).fetchall()
    daily: dict[date, list[int]] = {}
    null_times = 0
    pending = 0
    for row in rows:
        image_time = row["image_time"]
        is_used = row["is_used"]
        if image_time is None:
            null_times += 1
            continue
        if is_used not in (0, 1):
            pending += 1
            continue
        day = _utc_day(image_time)
        counts = daily.setdefault(day, [0, 0])
        counts[0 if is_used == 1 else 1] += 1

    timeline = tuple(
        DailyUsage(day, used=counts[0], unused=counts[1])
        for day, counts in sorted(daily.items())
    )
    notices: list[str] = []
    if not rows:
        notices.append("No image metadata rows are available for the QC timeline.")
    if null_times:
        notices.append(
            f"{null_times} image row(s) have no image time and cannot be plotted."
        )
    if pending:
        notices.append(f"{pending} dated image row(s) do not yet have a QC decision.")
    return TimelineReport(timeline, null_times, pending, " ".join(notices) or None)


def sample_excluded_thumbnails(
    connection: sqlite3.Connection,
    *,
    images_dir: Path | None = None,
    limit: int = 16,
    seed: int = 0,
) -> ThumbnailReport:
    """Load a deterministic sample of excluded products with reason labels."""
    if limit < 0:
        raise ValueError("thumbnail limit must be non-negative")
    missing = _missing_columns(
        connection,
        {
            "product_id",
            "is_used",
            "is_hand_flagged_bad",
            "is_saturn_target",
            "has_image_time",
            "is_expected_shape",
        },
    )
    if missing is not None:
        return ThumbnailReport((), missing)

    candidates = connection.execute(
        """
        SELECT product_id, is_hand_flagged_bad, is_saturn_target,
               has_image_time, is_expected_shape
        FROM image_metadata
        WHERE is_used = 0
        ORDER BY product_id
        """
    ).fetchall()
    if not candidates:
        return ThumbnailReport((), "No excluded QC images are available.")

    selected = random.Random(seed).sample(candidates, min(limit, len(candidates)))
    selected.sort(key=lambda row: row["product_id"])
    root = config.IMAGES_DIR if images_dir is None else images_dir
    thumbnails: list[ExcludedThumbnail] = []
    load_failures = 0
    undetermined = 0
    for row in selected:
        values = tuple(row[index] for index in range(1, 5))
        if any(value not in (0, 1) for value in values):
            reasons = ("QC reasons not yet available",)
            undetermined += 1
        else:
            reasons = tuple(_reason_label(reason) for reason in _reason_keys(*values))
            if not reasons:
                reasons = ("excluded for an undetermined reason",)
                undetermined += 1
        path = root / f"{row['product_id']}.pkl"
        try:
            with path.open("rb") as stream:
                image = np.asarray(pickle.load(stream), dtype=np.float32)
            load_error = None
        except Exception as error:
            image = None
            load_error = str(error)
            load_failures += 1
        thumbnails.append(
            ExcludedThumbnail(row["product_id"], reasons, image, load_error)
        )

    notices: list[str] = []
    if load_failures:
        notices.append(f"{load_failures} sampled image(s) could not be loaded.")
    if undetermined:
        notices.append(f"{undetermined} sampled row(s) have incomplete QC reasons.")
    return ThumbnailReport(tuple(thumbnails), " ".join(notices) or None)


def _reason_keys(
    is_hand_flagged_bad: int,
    is_saturn_target: int,
    has_image_time: int,
    is_expected_shape: int,
) -> tuple[str, ...]:
    reasons: list[str] = []
    if is_hand_flagged_bad == 1:
        reasons.append("hand_flagged_bad")
    if is_saturn_target == 0:
        reasons.append("not_saturn")
    if has_image_time == 0:
        reasons.append("missing_image_time")
    if is_expected_shape == 0:
        reasons.append("unexpected_shape")
    return tuple(reasons)


def _reason_label(reason: str) -> str:
    return dict(REASON_LABELS)[reason]


def _utc_day(value: datetime) -> date:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.date()
    return value.astimezone(UTC).date()


def _missing_columns(connection: sqlite3.Connection, required: set[str]) -> str | None:
    table = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'image_metadata'"
    ).fetchone()
    if table is None:
        return "QC diagnostics are unavailable because image_metadata is missing."
    available = {
        row["name"] for row in connection.execute("PRAGMA table_info(image_metadata)")
    }
    missing = sorted(required - available)
    if missing:
        return (
            "QC diagnostics are unavailable because image_metadata lacks: "
            + ", ".join(missing)
        )
    return None


def _summary_message(
    *,
    empty: bool,
    pending: int,
    empty_text: str,
    pending_text: str,
) -> str | None:
    notices = [empty_text] if empty else []
    if pending:
        notices.append(f"{pending} {pending_text}")
    return " ".join(notices) or None
