"""Center-of-gravity diagnostics for QC-approved images."""

from __future__ import annotations

import logging
import math
import pickle
import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.typing import ArrayLike, NDArray

from voyager_flyby import config
from voyager_flyby.db import mark_complete, transaction
from voyager_flyby.image_ops import rescale_float, roi_percentiles
from voyager_flyby.pipeline import BaseStage

LOGGER = logging.getLogger(__name__)

IMAGE_COG_SCHEMA = """
CREATE TABLE IF NOT EXISTS image_cog (
  product_id        TEXT PRIMARY KEY,
  cog_row           REAL,
  cog_col           REAL,
  cog_spread_px     REAL,
  cog_edge_dist_px  REAL
)
"""


@dataclass(frozen=True, slots=True)
class CogDiagnostics:
    """Raw intensity-weighted position and shape diagnostics."""

    cog_row: float | None
    cog_col: float | None
    cog_spread_px: float | None
    cog_edge_dist_px: float | None


NULL_DIAGNOSTICS = CogDiagnostics(None, None, None, None)


class CogStage(BaseStage):
    """Compute image centroids without depending on histogram normalization."""

    name = "cog"
    depends_on = ("ingest", "qc")
    stage_scoped = False

    def __init__(self, *, images_dir: Path | None = None) -> None:
        self.images_dir = config.IMAGES_DIR if images_dir is None else images_dir

    def setup(self, connection: sqlite3.Connection) -> None:
        """Create the diagnostic table owned by this stage."""
        connection.execute(IMAGE_COG_SCHEMA)

    def input_product_ids(self, connection: sqlite3.Connection) -> Iterable[str]:
        """Return only products accepted by quality control."""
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
        """Calculate pending products and atomically store data plus state."""
        for product_id in product_ids:
            diagnostics = self._diagnostics(product_id)
            with transaction(connection):
                connection.execute(
                    """
                    INSERT INTO image_cog (
                      product_id, cog_row, cog_col,
                      cog_spread_px, cog_edge_dist_px
                    ) VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(product_id) DO UPDATE SET
                      cog_row = excluded.cog_row,
                      cog_col = excluded.cog_col,
                      cog_spread_px = excluded.cog_spread_px,
                      cog_edge_dist_px = excluded.cog_edge_dist_px
                    """,
                    (
                        product_id,
                        diagnostics.cog_row,
                        diagnostics.cog_col,
                        diagnostics.cog_spread_px,
                        diagnostics.cog_edge_dist_px,
                    ),
                )
                mark_complete(connection, self.name, product_id)

    def image_path(self, product_id: str) -> Path:
        """Return the ingest pickle path for a product."""
        return self.images_dir / f"{product_id}.pkl"

    def _diagnostics(self, product_id: str) -> CogDiagnostics:
        path = self.image_path(product_id)
        try:
            image = _load_image(path)
        except Exception as error:
            LOGGER.warning("cannot load image %s for CoG: %s", path, error)
            return NULL_DIAGNOSTICS
        return compute_cog(image)


def compute_cog(image: ArrayLike) -> CogDiagnostics:
    """Compute local-rescaled, full-frame intensity-weighted diagnostics."""
    p01, p99 = roi_percentiles(image)
    weights = rescale_float(image, p01, p99)
    mass = float(np.sum(weights, dtype=np.float64))
    if not math.isfinite(mass) or mass <= 0.0:
        return NULL_DIAGNOSTICS

    row_weights = np.sum(weights, axis=1, dtype=np.float64)
    col_weights = np.sum(weights, axis=0, dtype=np.float64)
    row_indices = np.arange(weights.shape[0], dtype=np.float64)
    col_indices = np.arange(weights.shape[1], dtype=np.float64)
    cog_row = float(np.dot(row_weights, row_indices) / mass)
    cog_col = float(np.dot(col_weights, col_indices) / mass)

    squared_radius_sum = float(
        np.dot(row_weights, np.square(row_indices - cog_row))
        + np.dot(col_weights, np.square(col_indices - cog_col))
    )
    cog_spread_px = math.sqrt(max(0.0, squared_radius_sum / mass))
    cog_edge_dist_px = min(
        cog_row,
        cog_col,
        (weights.shape[0] - 1) - cog_row,
        (weights.shape[1] - 1) - cog_col,
    )
    values = (cog_row, cog_col, cog_spread_px, cog_edge_dist_px)
    if not all(math.isfinite(value) for value in values):
        return NULL_DIAGNOSTICS
    return CogDiagnostics(*values)


def _load_image(path: Path) -> NDArray[np.float32]:
    with path.open("rb") as stream:
        image = pickle.load(stream)
    return np.asarray(image, dtype=np.float32)
