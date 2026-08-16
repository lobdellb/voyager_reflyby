"""Intensity-weighted center-of-gravity diagnostics."""

from __future__ import annotations

import logging
import pickle
import sqlite3
from pathlib import Path

import numpy as np

from voyager_flyby import config
from voyager_flyby.db import connect, mark_complete, transaction
from voyager_flyby.images import load_image
from voyager_flyby.pipeline import RunStats, Stage
from voyager_flyby.stages.ingest import ensure_schema as ensure_ingest_schema
from voyager_flyby.stages.normalize import border_roi

LOGGER = logging.getLogger(__name__)


class CogStage(Stage):
    name = "cog"

    def __init__(
        self,
        *,
        images_dir: Path = config.IMAGES_DIR,
        percentiles: tuple[float, float] = config.NORMALIZE_PERCENTILES,
        border_margin_px: int = config.NORMALIZE_BORDER_MARGIN_PX,
    ) -> None:
        self.images_dir = Path(images_dir)
        self.percentiles = percentiles
        self.border_margin_px = border_margin_px

    def setup(self, connection: sqlite3.Connection) -> None:
        ensure_ingest_schema(connection)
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

    def input_product_ids(self, connection: sqlite3.Connection) -> set[str]:
        return {
            row["product_id"]
            for row in connection.execute(
                "SELECT product_id FROM image_metadata WHERE is_used = 1"
            )
        }

    def process_one(
        self,
        connection: sqlite3.Connection,
        product_id: str,
    ) -> None:
        diagnostics: tuple[float, float, float, float] | None
        try:
            image = load_image(product_id, images_dir=self.images_dir)
            diagnostics = calculate_cog(
                image,
                percentiles=self.percentiles,
                border_margin_px=self.border_margin_px,
            )
        except (
            OSError,
            EOFError,
            pickle.UnpicklingError,
            TypeError,
            ValueError,
        ) as error:
            LOGGER.warning("could not calculate CoG for %s: %s", product_id, error)
            diagnostics = None

        values = diagnostics or (None, None, None, None)
        with transaction(connection):
            connection.execute(
                """
                INSERT INTO image_cog (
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
            mark_complete(connection, self.name, product_id)


def calculate_cog(
    image: np.ndarray,
    *,
    percentiles: tuple[float, float] = config.NORMALIZE_PERCENTILES,
    border_margin_px: int = config.NORMALIZE_BORDER_MARGIN_PX,
) -> tuple[float, float, float, float] | None:
    roi = border_roi(image, border_margin_px)
    p01, p99 = np.percentile(roi, percentiles)
    if not np.isfinite(p01) or not np.isfinite(p99) or p99 <= p01:
        return None
    weights = np.clip((image - p01) / (p99 - p01), 0.0, 1.0)
    mass = float(weights.sum())
    if not np.isfinite(mass) or mass == 0:
        return None

    row_weights = weights.sum(axis=1)
    col_weights = weights.sum(axis=0)
    row_indices = np.arange(image.shape[0], dtype=np.float64)
    col_indices = np.arange(image.shape[1], dtype=np.float64)
    cog_row = float(np.dot(row_weights, row_indices) / mass)
    cog_col = float(np.dot(col_weights, col_indices) / mass)
    spread_squared = (
        np.dot(row_weights, (row_indices - cog_row) ** 2)
        + np.dot(col_weights, (col_indices - cog_col) ** 2)
    ) / mass
    spread = float(np.sqrt(spread_squared))
    edge_distance = float(
        min(
            cog_row,
            cog_col,
            image.shape[0] - 1 - cog_row,
            image.shape[1] - 1 - cog_col,
        )
    )
    return cog_row, cog_col, spread, edge_distance


def run(
    *,
    db_path: Path = config.DB_PATH,
    images_dir: Path = config.IMAGES_DIR,
) -> RunStats:
    connection = connect(db_path)
    try:
        return CogStage(images_dir=images_dir).run(connection)
    finally:
        connection.close()
