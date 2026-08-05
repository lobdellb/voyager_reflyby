"""Per-image intensity-weighted center-of-gravity diagnostics."""

from __future__ import annotations

import pickle
import sqlite3
from pathlib import Path
from typing import Any

import numpy as np

from voyager_flyby import config, db, pipeline
from voyager_flyby.stages import ingest

STAGE = "cog"

type CogDiagnostics = tuple[
    float | None,
    float | None,
    float | None,
    float | None,
]

NULL_DIAGNOSTICS: CogDiagnostics = (None, None, None, None)


class CogError(RuntimeError):
    """Raised when the CoG stage cannot inspect its database inputs."""


def setup_schema(connection: sqlite3.Connection) -> None:
    """Create the nullable center-of-gravity output table, idempotently."""
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS image_cog (
            product_id TEXT PRIMARY KEY,
            cog_row REAL,
            cog_col REAL,
            cog_spread_px REAL,
            cog_edge_dist_px REAL
        )
        """
    )
    connection.commit()


def eligible_product_ids(connection: sqlite3.Connection) -> tuple[str, ...]:
    """Return QC-approved products in deterministic order."""
    try:
        rows = connection.execute(
            """
            SELECT product_id
            FROM image_metadata
            WHERE is_used = 1
            ORDER BY product_id
            """
        )
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc).lower():
            raise
        raise CogError(
            "cannot run cog before ingest and QC create image_metadata"
        ) from exc
    return tuple(str(row["product_id"]) for row in rows)


def calculate_diagnostics(image: np.ndarray) -> CogDiagnostics:
    """Calculate locally rescaled centroid, RMS spread, and edge distance.

    Percentiles come only from the configured border-trimmed ROI. Their rescale
    is then applied to the full frame, so border pixels participate in every
    intensity-weighted diagnostic. Degenerate or non-finite inputs return four
    ``None`` values rather than a partially trustworthy result.
    """
    if not isinstance(image, np.ndarray) or image.ndim != 2 or image.size == 0:
        return NULL_DIAGNOSTICS

    margin = config.NORMALIZE_BORDER_MARGIN_PX
    if margin < 0:
        return NULL_DIAGNOSTICS
    roi = image[margin:-margin, margin:-margin] if margin else image
    if roi.size == 0:
        return NULL_DIAGNOSTICS

    try:
        with np.errstate(invalid="ignore", over="ignore"):
            thresholds: Any = np.percentile(roi, config.NORMALIZE_PERCENTILES)
    except (IndexError, TypeError, ValueError):
        return NULL_DIAGNOSTICS
    if np.size(thresholds) != 2:
        return NULL_DIAGNOSTICS

    p01, p99 = float(thresholds[0]), float(thresholds[1])
    span = p99 - p01
    if not np.isfinite((p01, p99, span)).all() or span <= 0.0:
        return NULL_DIAGNOSTICS

    try:
        values = np.asarray(image, dtype=np.float64)
    except (TypeError, ValueError):
        return NULL_DIAGNOSTICS
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        weights = np.clip((values - p01) / span, 0.0, 1.0)
        mass = float(weights.sum())
    if not np.isfinite(mass) or mass <= 0.0:
        return NULL_DIAGNOSTICS

    row_indices, col_indices = np.indices(image.shape, dtype=np.float64)
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        cog_row = float((weights * row_indices).sum() / mass)
        cog_col = float((weights * col_indices).sum() / mass)
        squared_radius = (row_indices - cog_row) ** 2 + (col_indices - cog_col) ** 2
        cog_spread_px = float(np.sqrt((weights * squared_radius).sum() / mass))
        cog_edge_dist_px = float(
            min(
                cog_row,
                cog_col,
                image.shape[0] - 1 - cog_row,
                image.shape[1] - 1 - cog_col,
            )
        )

    diagnostics = (cog_row, cog_col, cog_spread_px, cog_edge_dist_px)
    if not np.isfinite(diagnostics).all():
        return NULL_DIAGNOSTICS
    return diagnostics


def run(
    *,
    images_dir: str | Path | None = None,
    connection: sqlite3.Connection | None = None,
    db_path: str | Path | None = None,
) -> tuple[str, ...]:
    """Store diagnostics for pending QC-approved products and return their IDs."""
    owns_connection = connection is None
    if connection is None:
        connection = db.connect(db_path)

    try:
        setup_schema(connection)
        eligible = eligible_product_ids(connection)

        def process(conn: sqlite3.Connection, product_id: str) -> None:
            try:
                image = _load_image(product_id, images_dir)
            except CogError:
                diagnostics = NULL_DIAGNOSTICS
            else:
                diagnostics = calculate_diagnostics(image)
            conn.execute(
                """
                INSERT INTO image_cog (
                    product_id, cog_row, cog_col, cog_spread_px, cog_edge_dist_px
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(product_id) DO UPDATE SET
                    cog_row = excluded.cog_row,
                    cog_col = excluded.cog_col,
                    cog_spread_px = excluded.cog_spread_px,
                    cog_edge_dist_px = excluded.cog_edge_dist_px
                """,
                (product_id, *diagnostics),
            )

        return pipeline.run_pending(connection, STAGE, eligible, process)
    finally:
        if owns_connection:
            connection.close()


def _load_image(product_id: str, images_dir: str | Path | None = None) -> np.ndarray:
    path = ingest.image_path(product_id, images_dir)
    try:
        with path.open("rb") as stream:
            image = pickle.load(stream)
    except Exception as exc:
        raise CogError(
            f"cannot load CoG image for {product_id!r} at {path}: {exc}"
        ) from exc
    if not isinstance(image, np.ndarray):
        raise CogError(f"CoG image for {product_id!r} at {path} is not a numpy array")
    return image


__all__ = [
    "CogDiagnostics",
    "CogError",
    "NULL_DIAGNOSTICS",
    "calculate_diagnostics",
    "eligible_product_ids",
    "run",
    "setup_schema",
]
