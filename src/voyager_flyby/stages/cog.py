"""Intensity-weighted center-of-gravity diagnostics."""

from __future__ import annotations

import sqlite3

import numpy as np

from voyager_flyby import db, images, pipeline
from voyager_flyby.stages import ingest

STAGE = "cog"


def setup(connection: sqlite3.Connection) -> None:
    ingest.setup(connection)
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS image_cog (
            product_id TEXT PRIMARY KEY,
            cog_row REAL,
            cog_col REAL,
            cog_spread_px REAL,
            cog_edge_dist_px REAL,
            FOREIGN KEY(product_id) REFERENCES image_metadata(product_id)
        )
        """
    )


def input_ids(connection: sqlite3.Connection) -> list[str]:
    setup(connection)
    return [
        row["product_id"]
        for row in connection.execute(
            """
            SELECT product_id FROM image_metadata
            WHERE is_used = 1 ORDER BY product_id
            """
        )
    ]


def calculate(image: np.ndarray) -> tuple[float, float, float, float] | None:
    try:
        p01, p99 = images.thresholds(image)
        if p99 <= p01:
            return None
        weights = np.clip((image - p01) / (p99 - p01), 0.0, 1.0)
        mass = float(weights.sum(dtype=np.float64))
        if not np.isfinite(mass) or mass == 0:
            return None
        rows, columns = np.indices(image.shape, dtype=np.float64)
        cog_row = float((weights * rows).sum(dtype=np.float64) / mass)
        cog_col = float((weights * columns).sum(dtype=np.float64) / mass)
        squared_radius = (rows - cog_row) ** 2 + (columns - cog_col) ** 2
        spread = float(np.sqrt((weights * squared_radius).sum(dtype=np.float64) / mass))
        edge = float(
            min(
                cog_row,
                cog_col,
                image.shape[0] - 1 - cog_row,
                image.shape[1] - 1 - cog_col,
            )
        )
        return cog_row, cog_col, spread, edge
    except (OSError, TypeError, ValueError, FloatingPointError):
        return None


def run(connection: sqlite3.Connection) -> int:
    setup(connection)
    pending = pipeline.pending_ids(connection, STAGE, input_ids(connection))
    for product_id in pending:
        try:
            result = calculate(images.load(product_id))
        except (OSError, TypeError, ValueError, EOFError):
            result = None
        values = result if result is not None else (None, None, None, None)
        with db.transaction(connection):
            connection.execute(
                """
                INSERT INTO image_cog(
                    product_id, cog_row, cog_col, cog_spread_px, cog_edge_dist_px
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(product_id) DO UPDATE SET
                    cog_row = excluded.cog_row,
                    cog_col = excluded.cog_col,
                    cog_spread_px = excluded.cog_spread_px,
                    cog_edge_dist_px = excluded.cog_edge_dist_px
                """,
                (product_id, *values),
            )
            db.mark_complete(connection, STAGE, product_id)
    return len(pending)
