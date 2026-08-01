"""Center-of-gravity stage: intensity-weighted centroid diagnostics."""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path

import numpy as np

from voyager_flyby import config, db
from voyager_flyby.pipeline import register_stage

logger = logging.getLogger(__name__)

STAGE = "cog"


def compute_cog(
    image: np.ndarray,
    *,
    percentiles: tuple[float, float] = config.NORMALIZE_PERCENTILES,
    border: int = config.NORMALIZE_BORDER_MARGIN_PX,
) -> dict[str, float | None]:
    """Option B: local-rescale then intensity-weighted centroid.

    Returns dict with cog_row, cog_col, cog_spread_px, cog_edge_dist_px
    (all None if mass is zero).
    """
    h, w = image.shape
    roi = image[border : h - border, border : w - border]
    p01, p99 = np.percentile(roi, list(percentiles))
    denom = p99 - p01
    if denom == 0:
        v = np.zeros_like(image, dtype=np.float64)
    else:
        v = np.clip((image.astype(np.float64) - p01) / denom, 0.0, 1.0)

    m = float(v.sum())
    if m == 0.0:
        return {
            "cog_row": None,
            "cog_col": None,
            "cog_spread_px": None,
            "cog_edge_dist_px": None,
        }

    rows = np.arange(h, dtype=np.float64)[:, None]
    cols = np.arange(w, dtype=np.float64)[None, :]
    r_c = float((v * rows).sum() / m)
    c_c = float((v * cols).sum() / m)
    spread = float(np.sqrt((((rows - r_c) ** 2 + (cols - c_c) ** 2) * v).sum() / m))
    edge = float(min(r_c, c_c, (h - 1) - r_c, (w - 1) - c_c))
    return {
        "cog_row": r_c,
        "cog_col": c_c,
        "cog_spread_px": spread,
        "cog_edge_dist_px": edge,
    }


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
        try:
            image = db.load_image_pickle(pid, images_dir=img_dir)
            result = compute_cog(image)
        except Exception:
            logger.exception("cog failed for %s; writing NULLs", pid)
            result = {
                "cog_row": None,
                "cog_col": None,
                "cog_spread_px": None,
                "cog_edge_dist_px": None,
            }
        conn.execute(
            """
            INSERT INTO image_cog (
                product_id, cog_row, cog_col, cog_spread_px, cog_edge_dist_px
            ) VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(product_id) DO UPDATE SET
                cog_row = excluded.cog_row,
                cog_col = excluded.cog_col,
                cog_spread_px = excluded.cog_spread_px,
                cog_edge_dist_px = excluded.cog_edge_dist_px
            """,
            (
                pid,
                result["cog_row"],
                result["cog_col"],
                result["cog_spread_px"],
                result["cog_edge_dist_px"],
            ),
        )
        db.mark_completed(conn, STAGE, pid)
        n += 1

    conn.commit()
    logger.info("cog processed %d rows", n)
    return {"processed": n}
