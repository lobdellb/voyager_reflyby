"""Per-image percentile thresholds for low-fi histogram normalization."""

from __future__ import annotations

import pickle
import sqlite3
from pathlib import Path
from typing import Any

import numpy as np

from voyager_flyby import config, db, pipeline
from voyager_flyby.stages import ingest

STAGE = "normalize"


class NormalizeError(RuntimeError):
    """Raised when an eligible image cannot produce normalization thresholds."""


def setup_schema(connection: sqlite3.Connection) -> None:
    """Create the normalization output table, idempotently."""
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
        raise NormalizeError(
            "cannot run normalize before ingest and QC create image_metadata"
        ) from exc
    return tuple(str(row["product_id"]) for row in rows)


def calculate_thresholds(image: np.ndarray) -> tuple[float, float]:
    """Calculate configured percentiles over the border-trimmed ROI only."""
    margin = config.NORMALIZE_BORDER_MARGIN_PX
    roi = image[margin:-margin, margin:-margin] if margin else image
    try:
        thresholds: Any = np.percentile(roi, config.NORMALIZE_PERCENTILES)
    except (IndexError, TypeError, ValueError) as exc:
        raise NormalizeError(
            "cannot calculate normalization percentiles over the configured ROI"
        ) from exc
    if np.size(thresholds) != 2:
        raise NormalizeError("NORMALIZE_PERCENTILES must contain exactly two values")
    return float(thresholds[0]), float(thresholds[1])


def run(
    *,
    images_dir: str | Path | None = None,
    connection: sqlite3.Connection | None = None,
    db_path: str | Path | None = None,
) -> tuple[str, ...]:
    """Store thresholds for pending QC-approved products and return their IDs."""
    owns_connection = connection is None
    if connection is None:
        connection = db.connect(db_path)

    try:
        setup_schema(connection)
        eligible = eligible_product_ids(connection)

        def process(conn: sqlite3.Connection, product_id: str) -> None:
            image = _load_image(product_id, images_dir)
            p01, p99 = calculate_thresholds(image)
            conn.execute(
                """
                INSERT INTO histogram_norm (product_id, p01, p99)
                VALUES (?, ?, ?)
                ON CONFLICT(product_id) DO UPDATE SET
                    p01 = excluded.p01,
                    p99 = excluded.p99
                """,
                (product_id, p01, p99),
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
    except (OSError, pickle.PickleError, EOFError) as exc:
        raise NormalizeError(
            f"cannot load normalization image for {product_id!r} at {path}: {exc}"
        ) from exc
    if not isinstance(image, np.ndarray):
        raise NormalizeError(
            f"normalization image for {product_id!r} at {path} is not a numpy array"
        )
    return image


__all__ = [
    "NormalizeError",
    "calculate_thresholds",
    "eligible_product_ids",
    "run",
    "setup_schema",
]
