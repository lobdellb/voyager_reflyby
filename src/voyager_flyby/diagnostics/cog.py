"""Testable data helpers for the center-of-gravity diagnostic notebook."""

from __future__ import annotations

import math
import pickle
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from voyager_flyby import config

DEFAULT_THUMBNAIL_COUNT = 16


@dataclass(frozen=True, slots=True)
class CogPoint:
    """One complete, dated set of raw CoG diagnostics."""

    product_id: str
    image_time: datetime
    cog_row: float
    cog_col: float
    cog_spread_px: float
    cog_edge_dist_px: float


@dataclass(frozen=True, slots=True)
class TimelineReport:
    """Complete CoG timeline rows plus omitted-data context."""

    rows: tuple[CogPoint, ...]
    undated_count: int
    incomplete_count: int
    message: str | None = None


@dataclass(frozen=True, slots=True)
class CogThumbnail:
    """A timeline-sampled CoG row with its optional cached image."""

    point: CogPoint
    image: NDArray[np.float32] | None
    load_error: str | None = None


@dataclass(frozen=True, slots=True)
class ThumbnailReport:
    """Evenly sampled timeline thumbnails and load context."""

    rows: tuple[CogThumbnail, ...]
    message: str | None = None


def cog_timeline(connection: sqlite3.Connection) -> TimelineReport:
    """Return complete CoG rows ordered by UTC image time then product ID."""
    rows, undated, incomplete, message = _cog_candidates(connection)
    return TimelineReport(rows, undated, incomplete, message)


def sample_cog_thumbnails(
    connection: sqlite3.Connection,
    *,
    images_dir: Path | None = None,
    limit: int = DEFAULT_THUMBNAIL_COUNT,
) -> ThumbnailReport:
    """Load evenly spaced frames across the complete CoG timeline."""
    if limit < 0:
        raise ValueError("thumbnail limit must be non-negative")
    candidates, _undated, _incomplete, candidate_message = _cog_candidates(connection)
    selected = tuple(
        candidates[index] for index in _timeline_indices(len(candidates), limit)
    )
    root = config.IMAGES_DIR if images_dir is None else images_dir
    thumbnails: list[CogThumbnail] = []
    load_failures = 0
    for point in selected:
        path = root / f"{point.product_id}.pkl"
        try:
            with path.open("rb") as stream:
                image = np.asarray(pickle.load(stream), dtype=np.float32)
            load_error = None
        except Exception as error:
            image = None
            load_error = f"Cannot load {path.name}: {error}"
            load_failures += 1
        thumbnails.append(CogThumbnail(point, image, load_error))

    notices = [candidate_message] if candidate_message else []
    if load_failures:
        notices.append(f"{load_failures} sampled image(s) could not be loaded.")
    return ThumbnailReport(tuple(thumbnails), " ".join(notices) or None)


def _cog_candidates(
    connection: sqlite3.Connection,
) -> tuple[tuple[CogPoint, ...], int, int, str | None]:
    missing = _schema_message(connection)
    if missing is not None:
        return (), 0, 0, missing
    rows = connection.execute(
        """
        SELECT image_metadata.product_id, image_metadata.image_time,
               image_cog.cog_row, image_cog.cog_col,
               image_cog.cog_spread_px, image_cog.cog_edge_dist_px
        FROM image_metadata
        JOIN image_cog USING (product_id)
        WHERE image_metadata.is_used = 1
        ORDER BY image_metadata.image_time, image_metadata.product_id
        """
    ).fetchall()
    candidates: list[CogPoint] = []
    undated = 0
    incomplete = 0
    for row in rows:
        image_time = _coerce_datetime(row["image_time"])
        if image_time is None:
            undated += 1
            continue
        diagnostics = _coerce_diagnostics(
            row["cog_row"],
            row["cog_col"],
            row["cog_spread_px"],
            row["cog_edge_dist_px"],
        )
        if diagnostics is None:
            incomplete += 1
            continue
        candidates.append(
            CogPoint(
                product_id=row["product_id"],
                image_time=image_time,
                cog_row=diagnostics[0],
                cog_col=diagnostics[1],
                cog_spread_px=diagnostics[2],
                cog_edge_dist_px=diagnostics[3],
            )
        )
    candidates.sort(key=lambda row: (row.image_time, row.product_id))
    notices: list[str] = []
    if not rows:
        notices.append("No QC-used CoG rows are available.")
    if undated:
        notices.append(f"{undated} CoG row(s) have no valid image time.")
    if incomplete:
        notices.append(f"{incomplete} CoG row(s) have incomplete diagnostics.")
    return tuple(candidates), undated, incomplete, " ".join(notices) or None


def _timeline_indices(row_count: int, limit: int) -> tuple[int, ...]:
    if row_count == 0 or limit == 0:
        return ()
    if limit >= row_count:
        return tuple(range(row_count))
    if limit == 1:
        return (row_count // 2,)
    return tuple(round(index * (row_count - 1) / (limit - 1)) for index in range(limit))


def _schema_message(connection: sqlite3.Connection) -> str | None:
    requirements = {
        "image_metadata": {"product_id", "image_time", "is_used"},
        "image_cog": {
            "product_id",
            "cog_row",
            "cog_col",
            "cog_spread_px",
            "cog_edge_dist_px",
        },
    }
    for table_name, required in requirements.items():
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            (table_name,),
        ).fetchone()
        if exists is None:
            return f"CoG diagnostics are unavailable because {table_name} is missing."
        available = {
            row["name"]
            for row in connection.execute(f"PRAGMA table_info({table_name})")
        }
        missing = sorted(required - available)
        if missing:
            return (
                f"CoG diagnostics are unavailable because {table_name} lacks: "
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


def _coerce_diagnostics(*values: object) -> tuple[float, float, float, float] | None:
    try:
        diagnostics = tuple(float(value) for value in values)
    except (TypeError, ValueError):
        return None
    if len(diagnostics) != 4 or not all(math.isfinite(value) for value in diagnostics):
        return None
    return diagnostics
