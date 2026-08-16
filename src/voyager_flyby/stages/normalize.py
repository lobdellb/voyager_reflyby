"""Low-fidelity percentile normalization thresholds."""

from __future__ import annotations

import pickle
import sqlite3
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from voyager_flyby import config, db
from voyager_flyby.stages import ingest

STAGE = "normalize"

HISTOGRAM_NORM_SCHEMA = """
CREATE TABLE IF NOT EXISTS histogram_norm (
    product_id TEXT PRIMARY KEY,
    p01 REAL NOT NULL,
    p99 REAL NOT NULL
)
"""


def setup(connection: sqlite3.Connection) -> None:
    connection.execute(HISTOGRAM_NORM_SCHEMA)
    connection.commit()


def input_product_ids(connection: sqlite3.Connection) -> list[str]:
    if not db.table_exists(connection, "image_metadata"):
        return []
    return [
        row["product_id"]
        for row in connection.execute(
            """
            SELECT product_id
            FROM image_metadata
            WHERE is_used = 1
            ORDER BY product_id
            """
        )
    ]


def apply_rescale(
    image: NDArray[np.floating],
    p01: float,
    p99: float,
) -> NDArray[np.float32]:
    """Apply stored thresholds without producing NaNs for a flat range."""
    if p99 <= p01:
        return np.zeros(image.shape, dtype=np.float32)
    scaled = (image.astype(np.float32, copy=False) - p01) / (p99 - p01)
    return np.clip(scaled, 0.0, 1.0).astype(np.float32, copy=False)


def thresholds(
    image: NDArray[np.floating],
    *,
    percentiles: tuple[float, float] | None = None,
    border_margin_px: int | None = None,
) -> tuple[float, float]:
    """Calculate normalization thresholds over the configured inner ROI."""
    expected_shape = tuple(config.INGEST_EXPECTED_SHAPE)
    if image.shape != expected_shape:
        raise ValueError(f"expected image shape {expected_shape}, got {image.shape}")
    margin = (
        config.NORMALIZE_BORDER_MARGIN_PX
        if border_margin_px is None
        else border_margin_px
    )
    if margin < 0 or margin * 2 >= min(image.shape):
        raise ValueError(f"invalid normalization border margin: {margin}")
    roi = image[
        margin : image.shape[0] - margin,
        margin : image.shape[1] - margin,
    ]
    low, high = np.percentile(
        roi,
        percentiles or config.NORMALIZE_PERCENTILES,
    )
    return float(low), float(high)


def run(
    *,
    db_path: str | Path | None = None,
    images_dir: str | Path | None = None,
) -> None:
    """Compute thresholds for pending usable products."""
    connection = db.connect(db_path)
    try:
        setup(connection)
        completed = db.completed_product_ids(connection, STAGE)
        for product_id in input_product_ids(connection):
            if product_id in completed:
                continue
            path = ingest.image_path(product_id, images_dir)
            with path.open("rb") as stream:
                image = pickle.load(stream)
            p01, p99 = thresholds(image)
            with connection:
                connection.execute(
                    """
                    INSERT INTO histogram_norm(product_id, p01, p99)
                    VALUES (?, ?, ?)
                    ON CONFLICT(product_id) DO UPDATE SET
                        p01 = excluded.p01,
                        p99 = excluded.p99
                    """,
                    (product_id, p01, p99),
                )
                db.mark_completed(connection, STAGE, product_id)
    finally:
        connection.close()
