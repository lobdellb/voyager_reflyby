"""Low-fidelity histogram-threshold stage."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import numpy as np

from voyager_flyby import config
from voyager_flyby.db import connect, mark_complete, transaction
from voyager_flyby.images import load_image
from voyager_flyby.pipeline import RunStats, Stage
from voyager_flyby.stages.ingest import ensure_schema as ensure_ingest_schema


class NormalizeStage(Stage):
    name = "normalize"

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
            CREATE TABLE IF NOT EXISTS histogram_norm (
                product_id TEXT PRIMARY KEY,
                p01 REAL NOT NULL,
                p99 REAL NOT NULL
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
        image = load_image(product_id, images_dir=self.images_dir)
        roi = border_roi(image, self.border_margin_px)
        p01, p99 = np.percentile(roi, self.percentiles)
        with transaction(connection):
            connection.execute(
                """
                INSERT INTO histogram_norm(product_id, p01, p99)
                VALUES (?, ?, ?)
                ON CONFLICT(product_id) DO UPDATE SET
                    p01 = excluded.p01,
                    p99 = excluded.p99
                """,
                (product_id, float(p01), float(p99)),
            )
            mark_complete(connection, self.name, product_id)


def border_roi(image: np.ndarray, margin: int) -> np.ndarray:
    if margin < 0:
        raise ValueError("normalization border margin must be nonnegative")
    if margin == 0:
        return image
    if margin * 2 >= min(image.shape):
        raise ValueError(
            f"normalization border margin {margin} leaves an empty ROI "
            f"for shape {image.shape}"
        )
    return image[margin:-margin, margin:-margin]


def run(
    *,
    db_path: Path = config.DB_PATH,
    images_dir: Path = config.IMAGES_DIR,
) -> RunStats:
    connection = connect(db_path)
    try:
        return NormalizeStage(images_dir=images_dir).run(connection)
    finally:
        connection.close()
