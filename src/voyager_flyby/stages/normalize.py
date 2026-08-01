"""Low-fi histogram normalizer: store p01/p99 thresholds."""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path

import numpy as np

from voyager_flyby import config, db
from voyager_flyby.pipeline import register_stage

logger = logging.getLogger(__name__)

STAGE = "normalize"


def compute_percentiles(
    image: np.ndarray,
    *,
    percentiles: tuple[float, float] = config.NORMALIZE_PERCENTILES,
    border: int = config.NORMALIZE_BORDER_MARGIN_PX,
) -> tuple[float, float]:
    h, w = image.shape
    roi = image[border : h - border, border : w - border]
    p01, p99 = np.percentile(roi, list(percentiles))
    return float(p01), float(p99)


@register_stage(STAGE, depends_on=("ingest", "qc"))
def run(
    conn: sqlite3.Connection,
    *,
    images_dir: Path | None = None,
) -> dict:
    db.ensure_schema(conn)
    img_dir = Path(images_dir) if images_dir else config.IMAGES_DIR
    done = db.completed_product_ids(conn, STAGE)
    rows = conn.execute("SELECT product_id FROM image_metadata WHERE is_used = 1").fetchall()

    n = 0
    for row in rows:
        pid = row["product_id"]
        if pid in done:
            continue
        image = db.load_image_pickle(pid, images_dir=img_dir)
        p01, p99 = compute_percentiles(image)
        conn.execute(
            """
            INSERT INTO histogram_norm (product_id, p01, p99)
            VALUES (?, ?, ?)
            ON CONFLICT(product_id) DO UPDATE SET p01 = excluded.p01, p99 = excluded.p99
            """,
            (pid, p01, p99),
        )
        db.mark_completed(conn, STAGE, pid)
        n += 1

    conn.commit()
    logger.info("normalize processed %d rows", n)
    return {"processed": n}
