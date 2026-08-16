"""Intensity-weighted center-of-gravity diagnostics."""

from __future__ import annotations

import pickle
import sqlite3
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from voyager_flyby import db
from voyager_flyby.stages import ingest, normalize

STAGE = "cog"

IMAGE_COG_SCHEMA = """
CREATE TABLE IF NOT EXISTS image_cog (
    product_id TEXT PRIMARY KEY,
    cog_row REAL,
    cog_col REAL,
    cog_spread_px REAL,
    cog_edge_dist_px REAL
)
"""


def setup(connection: sqlite3.Connection) -> None:
    connection.execute(IMAGE_COG_SCHEMA)
    connection.commit()


def input_product_ids(connection: sqlite3.Connection) -> list[str]:
    return normalize.input_product_ids(connection)


def diagnostics(
    image: NDArray[np.floating],
) -> tuple[float, float, float, float] | None:
    """Calculate centroid, RMS spread, and distance to the nearest edge."""
    p01, p99 = normalize.thresholds(image)
    values = normalize.apply_rescale(image, p01, p99)
    mass = float(values.sum(dtype=np.float64))
    if mass == 0.0:
        return None
    row_coordinates = np.arange(values.shape[0], dtype=np.float64)
    column_coordinates = np.arange(values.shape[1], dtype=np.float64)
    row_weights = values.sum(axis=1, dtype=np.float64)
    column_weights = values.sum(axis=0, dtype=np.float64)
    cog_row = float(np.dot(row_coordinates, row_weights) / mass)
    cog_col = float(np.dot(column_coordinates, column_weights) / mass)
    mean_squared_radius = float(
        (
            np.dot(row_coordinates**2, row_weights)
            + np.dot(column_coordinates**2, column_weights)
        )
        / mass
    )
    spread_squared = max(
        0.0,
        mean_squared_radius - cog_row**2 - cog_col**2,
    )
    spread = float(np.sqrt(spread_squared))
    last_row = image.shape[0] - 1
    last_column = image.shape[1] - 1
    edge_distance = float(
        min(cog_row, cog_col, last_row - cog_row, last_column - cog_col)
    )
    return cog_row, cog_col, spread, edge_distance


def _store(
    connection: sqlite3.Connection,
    product_id: str,
    values: tuple[float, float, float, float] | None,
) -> None:
    row = values or (None, None, None, None)
    connection.execute(
        """
        INSERT INTO image_cog(
            product_id, cog_row, cog_col, cog_spread_px, cog_edge_dist_px
        )
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(product_id) DO UPDATE SET
            cog_row = excluded.cog_row,
            cog_col = excluded.cog_col,
            cog_spread_px = excluded.cog_spread_px,
            cog_edge_dist_px = excluded.cog_edge_dist_px
        """,
        (product_id, *row),
    )


def run(
    *,
    db_path: str | Path | None = None,
    images_dir: str | Path | None = None,
) -> None:
    """Compute CoG diagnostics for pending usable products."""
    connection = db.connect(db_path)
    try:
        setup(connection)
        completed = db.completed_product_ids(connection, STAGE)
        for product_id in input_product_ids(connection):
            if product_id in completed:
                continue
            try:
                with ingest.image_path(product_id, images_dir).open("rb") as stream:
                    image = pickle.load(stream)
            except (OSError, EOFError, pickle.UnpicklingError):
                values = None
            else:
                values = diagnostics(image)
            with connection:
                _store(connection, product_id, values)
                db.mark_completed(connection, STAGE, product_id)
    finally:
        connection.close()
