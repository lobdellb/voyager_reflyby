"""ORB keypoints for every film frame (turn 40), stored in the database.

Each frame is blurred by 1 source px, stretched, and resampled by its zoom
without rotation (`orb.build_view`), and up to ORB_MAX_FEATURES keypoints are
found where padding and dropouts are far enough away. A row holds the keypoints'
source pixels, strength, pyramid level and descriptors as binary columns (types
fixed per column, `orb.to_blob`), a digest of them, and the base geometry the view
was built from (stamps: a schedule change makes the row stale).

Detection runs in ORB_WORKERS processes, which read only the image pickles; the
main process writes each frame's row and its completion row together.
"""

from __future__ import annotations

import multiprocessing
import pickle
import sqlite3
import time
from pathlib import Path

import cv2
import numpy as np

from voyager_flyby import config, db, orb
from voyager_flyby.pipeline import LOCATION_REASON, STAGE_SCOPED, Stage, film_ids
from voyager_flyby.placement import Transform
from voyager_flyby.stages.ingest import pickle_path
from voyager_flyby.stages.orb_common import film_frames

SCHEMA = """
CREATE TABLE IF NOT EXISTS orb_features (
  product_id          TEXT PRIMARY KEY,
  n_keypoints         INTEGER NOT NULL,
  mask_fraction       REAL,              -- share of the view keypoints were allowed in
  source_rc           BLOB NOT NULL,     -- float32 (row, col) pairs, source px
  response            BLOB NOT NULL,     -- float32
  octave              BLOB NOT NULL,     -- int16
  descriptors         BLOB NOT NULL,     -- 32 uint8 per keypoint
  features_digest     TEXT NOT NULL,
  in_base_zoom        REAL,              -- stamps: the base geometry of the view
  in_base_center_row  REAL,
  in_base_center_col  REAL
)
"""

COLUMNS = (
    "product_id, n_keypoints, mask_fraction, source_rc, response, octave, descriptors, "
    "features_digest, in_base_zoom, in_base_center_row, in_base_center_col"
)

COMMIT_EVERY = 50


def detect_frame(image: np.ndarray, base: Transform) -> tuple[orb.Keypoints, float]:
    """One frame's keypoints, and the share of its view they were allowed in."""
    view = orb.build_view(image, base)
    return orb.detect(view, base), float((view.mask > 0).mean())


def _work(task: tuple[str, Transform, str]) -> tuple[str, orb.Keypoints, float]:
    pid, base, images_dir = task
    cv2.setNumThreads(1)
    with open(pickle_path(Path(images_dir), pid), "rb") as f:
        image = pickle.load(f)
    keypoints, mask_fraction = detect_frame(image, base)
    return pid, keypoints, mask_fraction


class OrbFeaturesStage(Stage):
    name = "orb_features"
    depends_on = ("ingest", "qc", "normalize", "saturn_centered_scaled")
    table = "orb_features"
    expensive = True
    cost = "15 min"
    stamps = {
        "in_base_zoom": ("saturn_centered_scaled", "zoom"),
        "in_base_center_row": ("saturn_centered_scaled", "center_row"),
        "in_base_center_col": ("saturn_centered_scaled", "center_col"),
    }
    config_exclude = {
        "IMAGES_DIR": LOCATION_REASON,
        "SOURCE_FILES_DIR": LOCATION_REASON,  # reached only via stages.ingest (pickle_path)
        "ORB_WORKERS": "how many processes share the work; the output is the same",
    }

    def __init__(self, images_dir: Path | None = None):
        self.images_dir = Path(images_dir) if images_dir else config.IMAGES_DIR

    def pending(self, conn: sqlite3.Connection) -> set[str]:
        film = film_ids(conn)
        if film is None:
            return {STAGE_SCOPED}
        return set(film) - db.done_ids(conn, self.name)

    def scope(self, conn: sqlite3.Connection) -> set[str] | None:
        film = film_ids(conn)
        return set(film) if film is not None else None

    def run(self, conn: sqlite3.Connection) -> None:
        conn.execute(SCHEMA)
        db.assert_schema(conn, "orb_features", COLUMNS)
        conn.commit()
        frames = film_frames(conn)
        todo_ids = self.pending(conn)
        todo = [f for f in frames if f.product_id in todo_ids]
        print(f"[orb_features] {len(frames)} film frames, {len(todo)} to do", flush=True)
        if not todo:
            return
        tasks = [(f.product_id, f.base, str(self.images_dir)) for f in todo]
        bases = {f.product_id: f.base for f in todo}
        t0 = time.monotonic()
        sql = f"INSERT OR REPLACE INTO orb_features ({COLUMNS}) VALUES ({','.join('?' * 11)})"
        # spawn, not fork: a fork after OpenCV has started threads deadlocks the workers
        ctx = multiprocessing.get_context("spawn")
        with ctx.Pool(config.ORB_WORKERS) as pool:
            for n, (pid, kp, mask_fraction) in enumerate(
                pool.imap_unordered(_work, tasks, chunksize=4), 1
            ):
                base = bases[pid]
                conn.execute(
                    sql,
                    (
                        pid,
                        len(kp),
                        mask_fraction,
                        orb.to_blob(kp.source_rc, np.float32),
                        orb.to_blob(kp.response, np.float32),
                        orb.to_blob(kp.octave, np.int16),
                        orb.to_blob(kp.descriptors, np.uint8),
                        kp.digest(),
                        base.zoom,
                        base.center_row,
                        base.center_col,
                    ),
                )
                db.mark_done(conn, self.name, pid)
                if n % COMMIT_EVERY == 0:
                    conn.commit()
                if n % 500 == 0:
                    print(
                        f"[orb_features] {n}/{len(todo)} {time.monotonic() - t0:.0f}s", flush=True
                    )
        conn.commit()
        print(f"[orb_features] done in {time.monotonic() - t0:.0f}s", flush=True)
