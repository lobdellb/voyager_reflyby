"""Low-fidelity percentile normalization thresholds."""

from __future__ import annotations

import pickle
import sqlite3
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from voyager_flyby import config
from voyager_flyby.db import connect, record_completion

STAGE = "normalize"


def setup(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS histogram_norm (
            product_id TEXT PRIMARY KEY,
            p01        REAL NOT NULL,
            p99        REAL NOT NULL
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


def thresholds(image: NDArray[np.float32]) -> tuple[float, float]:
    margin = config.NORMALIZE_BORDER_MARGIN_PX
    if margin < 0:
        raise ValueError("normalization border must be nonnegative")
    roi = image if margin == 0 else image[margin:-margin, margin:-margin]
    if roi.size == 0:
        raise ValueError("normalization border leaves an empty ROI")
    low, high = np.percentile(roi, config.NORMALIZE_PERCENTILES)
    return float(low), float(high)


def rescale_uint8(
    image: NDArray[np.float32],
    low: float,
    high: float,
) -> NDArray[np.uint8]:
    if not np.isfinite(low) or not np.isfinite(high) or high <= low:
        return np.zeros(image.shape, dtype=np.uint8)
    scaled = np.clip((image - low) / (high - low), 0.0, 1.0) * 255
    return scaled.astype(np.uint8)


def run() -> int:
    connection = connect()
    setup(connection)
    processed = 0
    try:
        from voyager_flyby.pipeline import pending_ids

        for product_id in pending_ids(connection, STAGE):
            low, high = thresholds(load_image(product_id))
            with connection:
                connection.execute(
                    """
                    INSERT INTO histogram_norm(product_id, p01, p99)
                    VALUES (?, ?, ?)
                    ON CONFLICT(product_id) DO UPDATE SET
                        p01 = excluded.p01,
                        p99 = excluded.p99
                    """,
                    (product_id, low, high),
                )
                record_completion(connection, STAGE, product_id)
            processed += 1
    finally:
        connection.close()
    return processed
