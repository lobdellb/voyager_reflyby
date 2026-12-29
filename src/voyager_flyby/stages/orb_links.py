"""One shift per pair from its stored matches, under the corrected rotation (turn 40).

For the pairs ALIGN_LINK_OFFSETS apart, each match becomes a candidate shift
`R_b v_b - R_a v_a` at the rotation each frame is rendered at (scheduled rotation
plus `rotation_fix`'s correction, or a hand pin's rotation where it sets one), and
the largest agreeing group decides it (`orb.measure_shift`). The runner-up group,
well away from it, is kept so `orb_solve` can refuse an ambiguous pair.

A row is re-voted only when something it used changed (either frame's surviving
keypoints, rotation or zoom); the others are carried over.
"""

from __future__ import annotations

import sqlite3
import time

import numpy as np

from voyager_flyby import config, db, orb
from voyager_flyby.pipeline import STAGE_SCOPED, WholeFilmStage
from voyager_flyby.stages.orb_common import (
    effective_rotations,
    film_frames,
    frames_digest,
    pins,
    rotation_fix,
    sql_digest,
)
from voyager_flyby.stages.orb_matches import pair_view_positions

SCHEMA = """
CREATE TABLE IF NOT EXISTS orb_links (
  product_id     TEXT NOT NULL,
  product_id_b   TEXT NOT NULL,
  offset         INTEGER NOT NULL,
  n_matches      INTEGER NOT NULL,
  n_inliers      INTEGER NOT NULL,
  n_runner_up    INTEGER NOT NULL,
  d_row          REAL,     -- y_b - y_a, rotated canvas px
  d_col          REAL,
  tol_px         REAL NOT NULL,
  kept_digest_a  TEXT NOT NULL,  -- what the vote used, so an unchanged pair is carried over
  kept_digest_b  TEXT NOT NULL,
  rot_a_deg      REAL NOT NULL,
  rot_b_deg      REAL NOT NULL,
  zoom_a         REAL NOT NULL,
  zoom_b         REAL NOT NULL,
  PRIMARY KEY (product_id, product_id_b)
)
"""

COLUMNS = (
    "product_id, product_id_b, offset, n_matches, n_inliers, n_runner_up, d_row, d_col, tol_px, "
    "kept_digest_a, kept_digest_b, rot_a_deg, rot_b_deg, zoom_a, zoom_b"
)


def _offsets_sql() -> str:
    return ", ".join(str(int(o)) for o in config.ALIGN_LINK_OFFSETS)


class OrbLinksStage(WholeFilmStage):
    name = "orb_links"
    depends_on = ("rotation_fix",)
    table = "orb_links"
    config_exclude = {
        "ORB_WORKERS": "reached via stages.orb_matches; not used here",
    }

    def inputs_digest(self, conn: sqlite3.Connection) -> str | None:
        matches = sql_digest(
            conn,
            "orb_matches",
            "SELECT product_id, product_id_b, kept_digest_a, kept_digest_b FROM orb_matches "
            f"WHERE offset IN ({_offsets_sql()}) ORDER BY product_id, product_id_b",
        )
        if matches is None or not db.table_exists(conn, "rotation_fix"):
            return None
        try:
            frames = film_frames(conn)
        except RuntimeError:
            return None
        rot = effective_rotations(frames, rotation_fix(conn), pins(conn))
        return orb.digest(frames_digest(frames), matches, orb.to_blob(rot, np.float64))

    def run(self, conn: sqlite3.Connection) -> None:
        if not self.pending(conn):
            print("[orb_links] up to date", flush=True)
            return
        conn.execute(SCHEMA)
        db.assert_schema(conn, "orb_links", COLUMNS)
        conn.commit()
        digest = self.inputs_digest(conn)
        if digest is None:
            raise RuntimeError("orb_links: orb_matches or rotation_fix is missing")
        frames = film_frames(conn)
        by_id = {f.product_id: f for f in frames}
        rot = dict(
            zip(
                (f.product_id for f in frames),
                effective_rotations(frames, rotation_fix(conn), pins(conn)),
                strict=True,
            )
        )
        old = {
            (r["product_id"], r["product_id_b"]): tuple(r)
            for r in conn.execute(f"SELECT {COLUMNS} FROM orb_links")
        }
        rows, reused = [], 0
        cache: dict = {}  # source_rc by product id: every film frame's, about 300 MB
        t0 = time.monotonic()
        matches = conn.execute(
            "SELECT product_id, product_id_b, offset, kept_digest_a, kept_digest_b, n_matches, "
            f"ia, ib FROM orb_matches WHERE offset IN ({_offsets_sql()}) "
            "ORDER BY product_id, product_id_b"
        ).fetchall()
        for k, m in enumerate(matches):
            a, b = m["product_id"], m["product_id_b"]
            fa, fb = by_id.get(a), by_id.get(b)
            if fa is None or fb is None:
                continue
            key = (
                m["kept_digest_a"],
                m["kept_digest_b"],
                rot[a],
                rot[b],
                fa.base.zoom,
                fb.base.zoom,
            )
            prev = old.get((a, b))
            if prev is not None and prev[9:15] == key and prev[2] == m["offset"]:
                rows.append(prev)
                reused += 1
                continue
            tol = orb.vote_tolerance(fa.base.zoom, fb.base.zoom)
            va, vb = pair_view_positions(conn, m, fa.base, fb.base, cache)
            shift = orb.measure_shift(va, vb, rot[a], rot[b], tol)
            d = shift.d if shift.d is not None else (None, None)
            rows.append(
                (
                    a,
                    b,
                    m["offset"],
                    m["n_matches"],
                    shift.n_inliers,
                    shift.n_runner_up,
                    None if d[0] is None else float(d[0]),
                    None if d[1] is None else float(d[1]),
                    tol,
                    *key,
                )
            )
            if (k + 1) % 5000 == 0:
                print(
                    f"[orb_links] {k + 1}/{len(matches)} pairs ({reused} carried over) "
                    f"{time.monotonic() - t0:.0f}s",
                    flush=True,
                )
        conn.execute("DELETE FROM orb_links")
        conn.executemany(f"INSERT INTO orb_links ({COLUMNS}) VALUES ({','.join('?' * 15)})", rows)
        db.mark_done(conn, self.name, STAGE_SCOPED)
        db.record_inputs(conn, self.name, digest)
        conn.commit()
        print(
            f"[orb_links] {len(rows)} links, {len(rows) - reused} voted, {reused} carried over, "
            f"{time.monotonic() - t0:.0f}s",
            flush=True,
        )
