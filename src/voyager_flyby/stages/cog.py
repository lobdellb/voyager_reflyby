"""Intensity-weighted center-of-gravity diagnostics."""

from __future__ import annotations

import logging
import pickle
import sqlite3
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from voyager_flyby import config
from voyager_flyby.db import connect, record_completion

STAGE = "cog"
LOGGER = logging.getLogger(__name__)


def setup(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS image_cog (
            product_id       TEXT PRIMARY KEY,
            cog_row          REAL,
            cog_col          REAL,
            cog_spread_px    REAL,
            cog_edge_dist_px REAL
        )
        """
    )
    connection.commit()


def input_ids(connection: sqlite3.Connection) -> list[str]:
    try:
        rows = connection.execute(
            """
            SELECT product_id
            FROM image_metadata
            WHERE is_used = 1
            ORDER BY product_id
            """
        )
    except sqlite3.OperationalError:
        return []
    return [row["product_id"] for row in rows]


def load_image(product_id: str) -> NDArray[np.float32]:
    path = Path(config.IMAGES_DIR) / f"{product_id}.pkl"
    with path.open("rb") as stream:
        image = pickle.load(stream)
    if not isinstance(image, np.ndarray) or image.dtype != np.float32:
        raise ValueError(f"{path} is not a float32 NumPy array")
    return image


def local_thresholds(image: NDArray[np.float32]) -> tuple[float, float]:
    margin = config.NORMALIZE_BORDER_MARGIN_PX
    if margin < 0:
        raise ValueError("CoG border must be nonnegative")
    roi = image if margin == 0 else image[margin:-margin, margin:-margin]
    if roi.size == 0:
        raise ValueError("CoG border leaves an empty percentile ROI")
    low, high = np.percentile(roi, config.NORMALIZE_PERCENTILES)
    return float(low), float(high)


def calculate(
    image: NDArray[np.float32],
) -> tuple[float, float, float, float] | None:
    low, high = local_thresholds(image)
    if not np.isfinite(low) or not np.isfinite(high) or high <= low:
        return None
    weights = np.clip((image - low) / (high - low), 0.0, 1.0)
    mass = float(weights.sum(dtype=np.float64))
    if not np.isfinite(mass) or mass <= 0:
        return None

    row_indices = np.arange(image.shape[0], dtype=np.float64)
    col_indices = np.arange(image.shape[1], dtype=np.float64)
    row_weights = weights.sum(axis=1, dtype=np.float64)
    col_weights = weights.sum(axis=0, dtype=np.float64)
    cog_row = float(np.dot(row_indices, row_weights) / mass)
    cog_col = float(np.dot(col_indices, col_weights) / mass)
    row_distance = (row_indices - cog_row) ** 2
    col_distance = (col_indices - cog_col) ** 2
    variance = (
        float(np.dot(row_distance, row_weights))
        + float(np.dot(col_distance, col_weights))
    ) / mass
    spread = float(np.sqrt(variance))
    edge = float(
        min(
            cog_row,
            cog_col,
            image.shape[0] - 1 - cog_row,
            image.shape[1] - 1 - cog_col,
        )
    )
    values = (cog_row, cog_col, spread, edge)
    return values if all(np.isfinite(value) for value in values) else None


def run() -> int:
    connection = connect()
    setup(connection)
    processed = 0
    try:
        from voyager_flyby.pipeline import pending_ids

        for product_id in pending_ids(connection, STAGE):
            try:
                result = calculate(load_image(product_id))
            except (OSError, EOFError, pickle.UnpicklingError, ValueError) as error:
                LOGGER.warning("could not calculate CoG for %s: %s", product_id, error)
                result = None
            values = result or (None, None, None, None)
            with connection:
                connection.execute(
                    """
                    INSERT INTO image_cog(
                        product_id, cog_row, cog_col,
                        cog_spread_px, cog_edge_dist_px
                    )
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(product_id) DO UPDATE SET
                        cog_row = excluded.cog_row,
                        cog_col = excluded.cog_col,
                        cog_spread_px = excluded.cog_spread_px,
                        cog_edge_dist_px = excluded.cog_edge_dist_px
                    """,
                    (product_id, *values),
                )
                record_completion(connection, STAGE, product_id)
            processed += 1
    finally:
        connection.close()
    return processed
