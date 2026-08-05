"""Low-fidelity histogram normalization threshold stage."""

from __future__ import annotations

import pickle
import sqlite3
from collections.abc import Iterable, Sequence
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from voyager_flyby import config
from voyager_flyby.db import mark_complete, transaction
from voyager_flyby.image_ops import roi_percentiles
from voyager_flyby.pipeline import BaseStage

HISTOGRAM_NORM_SCHEMA = """
CREATE TABLE IF NOT EXISTS histogram_norm (
  product_id TEXT PRIMARY KEY,
  p01        REAL,
  p99        REAL
)
"""


class NormalizeStage(BaseStage):
    """Measure ROI brightness thresholds for QC-approved image products."""

    name = "normalize"
    depends_on = ("ingest", "qc")
    stage_scoped = False

    def __init__(self, *, images_dir: Path | None = None) -> None:
        self.images_dir = config.IMAGES_DIR if images_dir is None else images_dir

    def setup(self, connection: sqlite3.Connection) -> None:
        """Create the normalization table owned by this stage."""
        connection.execute(HISTOGRAM_NORM_SCHEMA)

    def input_product_ids(self, connection: sqlite3.Connection) -> Iterable[str]:
        """Return only metadata products accepted by quality control."""
        rows = connection.execute(
            """
            SELECT product_id
            FROM image_metadata
            WHERE is_used = 1
            ORDER BY product_id
            """
        )
        return (row["product_id"] for row in rows)

    def process(
        self, connection: sqlite3.Connection, product_ids: Sequence[str]
    ) -> None:
        """Measure and store pending products serially."""
        for product_id in product_ids:
            image = _load_image(self.image_path(product_id))
            p01, p99 = roi_percentiles(image)
            with transaction(connection):
                connection.execute(
                    """
                    INSERT INTO histogram_norm (product_id, p01, p99)
                    VALUES (?, ?, ?)
                    ON CONFLICT (product_id) DO UPDATE SET
                      p01 = excluded.p01,
                      p99 = excluded.p99
                    """,
                    (product_id, p01, p99),
                )
                mark_complete(connection, self.name, product_id)

    def image_path(self, product_id: str) -> Path:
        """Return the ingest pickle path for a product."""
        return self.images_dir / f"{product_id}.pkl"


def _load_image(path: Path) -> NDArray[np.float32]:
    with path.open("rb") as stream:
        image = pickle.load(stream)
    return np.asarray(image, dtype=np.float32)
