"""Source pixels where keypoints recur whatever the scene (turn 40).

A tiny spot that yields keypoints in far more frames than the pixels around it
belongs to the camera (a blemish, reseau residue), and such points would match each
other at "the camera did not move". One map per camera over the whole film
(`orb_blemish_map`), and per frame which of its keypoints survive it
(`orb_blemishes`: a packed bit per keypoint and a digest that `orb_matches` stamps,
so only frames whose surviving keypoints changed are matched again).
"""

from __future__ import annotations

import sqlite3

import numpy as np

from voyager_flyby import db, orb
from voyager_flyby.pipeline import STAGE_SCOPED, WholeFilmStage
from voyager_flyby.stages.orb_common import film_frames, load_source_rc

SCHEMA = """
CREATE TABLE IF NOT EXISTS orb_blemish_map (
  camera     TEXT PRIMARY KEY,
  n_frames   INTEGER NOT NULL,
  n_bins     INTEGER NOT NULL,
  counts     BLOB NOT NULL,     -- int32, n_bins x n_bins, frames with a keypoint in the bin
  flagged    BLOB NOT NULL      -- uint8 0/1, n_bins x n_bins
);
CREATE TABLE IF NOT EXISTS orb_blemishes (
  product_id   TEXT PRIMARY KEY,
  camera       TEXT NOT NULL,
  n_kept       INTEGER NOT NULL,
  n_removed    INTEGER NOT NULL,
  kept         BLOB NOT NULL,   -- numpy.packbits of one bool per keypoint
  kept_digest  TEXT NOT NULL    -- the frame's features digest + its kept bits
)
"""

MAP_COLUMNS = "camera, n_frames, n_bins, counts, flagged"
COLUMNS = "product_id, camera, n_kept, n_removed, kept, kept_digest"


class OrbBlemishesStage(WholeFilmStage):
    name = "orb_blemishes"
    depends_on = ("orb_features",)
    table = "orb_blemishes"

    def inputs_digest(self, conn: sqlite3.Connection) -> str | None:
        if not db.table_exists(conn, "orb_features"):
            return None
        try:
            frames = film_frames(conn)
        except RuntimeError:
            return None
        have = dict(conn.execute("SELECT product_id, features_digest FROM orb_features"))
        if any(f.product_id not in have for f in frames):
            return None
        return orb.digest(*(f"{f.product_id}:{f.camera}:{have[f.product_id]}" for f in frames))

    def run(self, conn: sqlite3.Connection) -> None:
        if not self.pending(conn):
            print("[orb_blemishes] up to date", flush=True)
            return
        conn.executescript(SCHEMA)
        db.assert_schema(conn, "orb_blemish_map", MAP_COLUMNS)
        db.assert_schema(conn, "orb_blemishes", COLUMNS)
        digest = self.inputs_digest(conn)
        if digest is None:
            raise RuntimeError("orb_blemishes: some film frames have no orb_features row")
        frames = film_frames(conn)
        features = dict(conn.execute("SELECT product_id, features_digest FROM orb_features"))
        conn.execute("DELETE FROM orb_blemish_map")
        conn.execute("DELETE FROM orb_blemishes")
        nb = orb.n_bins()
        for camera in sorted({f.camera for f in frames}):
            chosen = [f for f in frames if f.camera == camera]
            positions = [load_source_rc(conn, f.product_id) for f in chosen]
            counts = orb.count_map(positions)
            flagged = orb.flag_bins(counts, len(chosen))
            conn.execute(
                f"INSERT INTO orb_blemish_map ({MAP_COLUMNS}) VALUES (?,?,?,?,?)",
                (
                    camera,
                    len(chosen),
                    nb,
                    orb.to_blob(counts, np.int32),
                    orb.to_blob(flagged, np.uint8),
                ),
            )
            removed_total = 0
            for f, source_rc in zip(chosen, positions, strict=True):
                kept = ~orb.is_blemished(source_rc, flagged)
                packed = np.packbits(kept).tobytes()
                removed_total += int((~kept).sum())
                conn.execute(
                    f"INSERT INTO orb_blemishes ({COLUMNS}) VALUES (?,?,?,?,?,?)",
                    (
                        f.product_id,
                        camera,
                        int(kept.sum()),
                        int((~kept).sum()),
                        packed,
                        orb.digest(features[f.product_id], packed),
                    ),
                )
            total = sum(len(p) for p in positions)
            print(
                f"[orb_blemishes] {camera}: {len(chosen)} frames, {int(flagged.sum())} bins "
                f"flagged, {removed_total}/{total} keypoints set aside",
                flush=True,
            )
        db.mark_done(conn, self.name, STAGE_SCOPED)
        db.record_inputs(conn, self.name, digest)
        conn.commit()
