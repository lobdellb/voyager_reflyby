"""Low-fi histogram normalizer: per-image percentile thresholds.

For each used image, computes (p01, p99) percentiles over the frame minus a
border margin, and stores only the thresholds. The actual rescale is applied
on the fly wherever the image is displayed (export, notebooks, future
stages) — no new pickle files.

The percentiles ignore pixels below an absolute floor, because regions the
camera never delivered carry a large negative pedestal and would otherwise
capture p01 and relevel the whole frame. The reasoning lives in
`voyager_flyby.stretch`, which is shared with `triage.stretch_pipeline` so the
two cannot drift.

Config (NORMALIZE_PERCENTILES, NORMALIZE_BORDER_MARGIN_PX,
NORMALIZE_PEDESTAL_FLOOR_DN, NORMALIZE_MIN_ROI_FRACTION) lives in config.py;
the operator manually dirties this stage after editing it
(`inv mark-dirty normalize`).
"""

import pickle
import sqlite3
from pathlib import Path

import numpy as np

from voyager_flyby import config, db, stretch
from voyager_flyby.pipeline import Stage
from voyager_flyby.stages.ingest import pickle_path

SCHEMA = """
CREATE TABLE IF NOT EXISTS histogram_norm (
  product_id TEXT PRIMARY KEY,
  p01        REAL,
  p99        REAL
)
"""

COMMIT_EVERY = 200


def border_roi(image: np.ndarray, margin: int) -> np.ndarray:
    """Kept as an alias; the implementation lives in `stretch` so it cannot drift."""
    return stretch.border_roi(image, margin)


class NormalizeStage(Stage):
    name = "normalize"
    depends_on = ("ingest", "qc")

    def __init__(self, images_dir: Path | None = None):
        self.images_dir = Path(images_dir) if images_dir else config.IMAGES_DIR

    def run(self, conn: sqlite3.Connection) -> None:
        conn.execute(SCHEMA)
        conn.commit()

        done = db.done_ids(conn, self.name)
        rows = conn.execute("SELECT product_id FROM image_metadata WHERE is_used = 1").fetchall()
        pending = [r["product_id"] for r in rows if r["product_id"] not in done]
        print(f"[normalize] {len(pending)} pending of {len(rows)} used images")

        for i, product_id in enumerate(pending):
            with open(pickle_path(self.images_dir, product_id), "rb") as f:
                image = pickle.load(f)
            p01, p99 = stretch.percentile_thresholds(image)
            conn.execute(
                "INSERT OR REPLACE INTO histogram_norm (product_id, p01, p99) VALUES (?, ?, ?)",
                (product_id, float(p01), float(p99)),
            )
            db.mark_done(conn, self.name, product_id)
            if (i + 1) % COMMIT_EVERY == 0:
                conn.commit()
        conn.commit()
