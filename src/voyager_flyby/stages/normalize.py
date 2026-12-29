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
from voyager_flyby.pipeline import LOCATION_REASON, Stage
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
    # `spice` because the white point is now taken inside Saturn's predicted
    # disc + rings; see `stretch.upper_threshold`.
    depends_on = ("ingest", "qc", "spice")
    table = "histogram_norm"
    expensive = True
    cost = "9 min for a full run"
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
        # The geometry join is optional so the stage still runs against a
        # database where `spice` has not been built: without it every frame just
        # falls back to a whole-frame white point, which is the pre-turn-16
        # behaviour rather than an error.
        tables = {
            r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        if "spice_geometry" in tables:
            rows = conn.execute(
                """
                SELECT m.product_id, s.saturn_row, s.saturn_col, s.saturn_eq_radius_px
                FROM image_metadata m
                LEFT JOIN spice_geometry s USING (product_id)
                WHERE m.is_used = 1
                """
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT product_id, NULL AS saturn_row, NULL AS saturn_col, "
                "NULL AS saturn_eq_radius_px FROM image_metadata WHERE is_used = 1"
            ).fetchall()
        pending = [r for r in rows if r["product_id"] not in done]
        print(f"[normalize] {len(pending)} pending of {len(rows)} used images")

        no_geometry = 0
        for i, row in enumerate(pending):
            product_id = row["product_id"]
            with open(pickle_path(self.images_dir, product_id), "rb") as f:
                image = pickle.load(f)
            p01, p99 = stretch.percentile_thresholds(image)
            if row["saturn_eq_radius_px"] is None:
                no_geometry += 1
            p99 = stretch.upper_threshold(
                image, p99, row["saturn_row"], row["saturn_col"], row["saturn_eq_radius_px"]
            )
            conn.execute(
                "INSERT OR REPLACE INTO histogram_norm (product_id, p01, p99) VALUES (?, ?, ?)",
                (product_id, float(p01), float(p99)),
            )
            db.mark_done(conn, self.name, product_id)
            if (i + 1) % COMMIT_EVERY == 0:
                conn.commit()
        conn.commit()
        if no_geometry:
            print(f"[normalize] {no_geometry} image(s) had no geometry; whole-frame white point")
