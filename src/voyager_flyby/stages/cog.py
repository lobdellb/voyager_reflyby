"""Center of gravity: local-rescale, then intensity-weighted centroid.

Independent of the normalize stage (recomputes its own local percentiles) so
it stays correct even if the normalizer's ROI changes.

Limitations — read before trusting these numbers (build.md §4.5): neither
cog_edge_dist_px nor cog_spread_px is a standalone confidence signal without
Saturn's predicted apparent size, which is not wired up this turn. No derived
cog_confidence scalar; raw diagnostics only.
"""

import pickle
import sqlite3
from pathlib import Path

import numpy as np

from voyager_flyby import config, db
from voyager_flyby.pipeline import LOCATION_REASON, Stage
from voyager_flyby.stages.ingest import pickle_path

SCHEMA = """
CREATE TABLE IF NOT EXISTS image_cog (
  product_id        TEXT PRIMARY KEY,
  cog_row           REAL,
  cog_col           REAL,
  cog_spread_px     REAL,
  cog_edge_dist_px  REAL
)
"""

COMMIT_EVERY = 200


def centroid_stats(v: np.ndarray) -> tuple[float, float, float, float] | None:
    """Intensity-weighted centroid over the full frame.

    Returns (cog_row, cog_col, spread_px, edge_dist_px) — row 0 at top,
    col 0 at left, spread = weighted RMS radius — or None when total mass
    is zero.
    """
    v = v.astype(np.float64)
    m = v.sum()
    if m == 0:
        return None
    n_rows, n_cols = v.shape
    r, c = np.meshgrid(np.arange(n_rows), np.arange(n_cols), indexing="ij")
    r_c = (v * r).sum() / m
    c_c = (v * c).sum() / m
    spread = np.sqrt((((r - r_c) ** 2 + (c - c_c) ** 2) * v).sum() / m)
    edge_dist = min(r_c, c_c, (n_rows - 1) - r_c, (n_cols - 1) - c_c)
    return float(r_c), float(c_c), float(spread), float(edge_dist)


def compute_cog(image: np.ndarray) -> tuple[float, float, float, float] | None:
    """Local-rescale then centroid, or None when the frame carries no signal.

    Percentiles are computed over the border ROI; the clip/rescale and the
    centroid math run over the full frame (border pixels included — only the
    percentile computation is ROI-masked). A flat ROI (p99 <= p01) means the
    rescale is undefined, treated the same as zero total mass.
    """
    margin = config.NORMALIZE_BORDER_MARGIN_PX
    roi = image[margin:-margin, margin:-margin]
    p01, p99 = np.percentile(roi, config.NORMALIZE_PERCENTILES)
    if p99 <= p01:
        return None
    v = np.clip((image.astype(np.float64) - p01) / (p99 - p01), 0.0, 1.0)
    return centroid_stats(v)


class CogStage(Stage):
    name = "cog"
    depends_on = ("ingest", "qc")
    table = "image_cog"
    expensive = True
    cost = "47 min for a full run"
    config_exclude = {
        "IMAGES_DIR": LOCATION_REASON,
        "SOURCE_FILES_DIR": LOCATION_REASON,  # reached only via stages.ingest (pickle_path)
    }

    def __init__(self, images_dir: Path | None = None):
        self.images_dir = Path(images_dir) if images_dir else config.IMAGES_DIR

    def run(self, conn: sqlite3.Connection) -> None:
        conn.execute(SCHEMA)
        conn.commit()

        done = db.done_ids(conn, self.name)
        rows = conn.execute("SELECT product_id FROM image_metadata WHERE is_used = 1").fetchall()
        pending = [r["product_id"] for r in rows if r["product_id"] not in done]
        print(f"[cog] {len(pending)} pending of {len(rows)} used images")

        for i, product_id in enumerate(pending):
            try:
                with open(pickle_path(self.images_dir, product_id), "rb") as f:
                    image = pickle.load(f)
                result = compute_cog(image)
            except OSError:
                result = None  # failed load -> NULL diagnostics, per spec
            if result is None:
                values = (product_id, None, None, None, None)
            else:
                values = (product_id, *result)
            conn.execute(
                "INSERT OR REPLACE INTO image_cog"
                " (product_id, cog_row, cog_col, cog_spread_px, cog_edge_dist_px)"
                " VALUES (?, ?, ?, ?, ?)",
                values,
            )
            db.mark_done(conn, self.name, product_id)
            if (i + 1) % COMMIT_EVERY == 0:
                conn.commit()
        conn.commit()
