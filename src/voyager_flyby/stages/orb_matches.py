"""Every film frame matched against the frames ORB_MATCH_OFFSETS later (turn 40).

A row per pair holds the ratio-test matches -- the closest ORB_MAX_MATCHES by
descriptor distance, as the indices of the two keypoints in `orb_features` and the
distance -- and a rotation + scale + shift fit of them (`orb.fit_similarity`),
which does not assume the scheduled rotation and is what `rotation_fix` measures
from. Nothing here depends on a rotation: turning matches into a shift is
`orb_links`'s job, after the rotation fix.

A frame owns the pairs that start at it. It is pending when it has no completion
row, when its stored pairs are not the ones the film's frame list now calls for,
or when either frame's surviving keypoints (`orb_blemishes.kept_digest`, stamped
on each pair) have changed.

Matching runs in ORB_WORKERS processes on blocks of consecutive frames; the main
process reads their keypoints from the database, hands them over, and writes the
results, so the workers never touch the database.
"""

from __future__ import annotations

import multiprocessing
import sqlite3
import time
from collections import deque

import cv2
import numpy as np

from voyager_flyby import config, db, orb
from voyager_flyby.pipeline import STAGE_SCOPED, Stage, film_ids
from voyager_flyby.placement import Transform
from voyager_flyby.stages.orb_common import (
    FilmFrame,
    film_frames,
    kept_mask,
    load_keypoints,
    load_source_rc,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS orb_matches (
  product_id     TEXT NOT NULL,     -- frame a
  product_id_b   TEXT NOT NULL,     -- frame b, `offset` film frames later
  offset         INTEGER NOT NULL,
  kept_digest_a  TEXT NOT NULL,     -- stamps: orb_blemishes.kept_digest of a and b
  kept_digest_b  TEXT NOT NULL,
  n_matches      INTEGER NOT NULL,
  ia             BLOB NOT NULL,     -- uint16 keypoint index in a, per match
  ib             BLOB NOT NULL,     -- uint16 keypoint index in b
  dist           BLOB NOT NULL,     -- uint16 descriptor distance
  fit_inliers    INTEGER NOT NULL,
  fit_rot_deg    REAL,              -- theta in v_b = s R(theta) v_a + t
  fit_scale      REAL,
  fit_spread_px  REAL,
  PRIMARY KEY (product_id, product_id_b)
)
"""

COLUMNS = (
    "product_id, product_id_b, offset, kept_digest_a, kept_digest_b, n_matches, ia, ib, dist, "
    "fit_inliers, fit_rot_deg, fit_scale, fit_spread_px"
)

BLOCK = 200  # frames per worker task


def expected_pairs(film: list[str]) -> dict[str, list[tuple[str, int]]]:
    """For each frame, the (partner, offset) pairs the film's frame list calls for."""
    n = len(film)
    return {
        pid: [(film[i + off], off) for off in config.ORB_MATCH_OFFSETS if i + off < n]
        for i, pid in enumerate(film)
    }


def match_pair(
    a: tuple[np.ndarray, np.ndarray, np.ndarray], b: tuple[np.ndarray, np.ndarray, np.ndarray]
) -> tuple:
    """`a`, `b`: (full index of each kept keypoint, its view position, its descriptor).
    Returns (n, ia, ib, dist, fit) with indices into the full keypoint arrays."""
    ka, va, da = a
    kb, vb, db_ = b
    ia, ib, dist = orb.match_descriptors(da, db_)
    fit = orb.fit_similarity(va[ia], vb[ib])
    return len(ia), ka[ia], kb[ib], dist, fit


def _work(task) -> list[tuple]:
    """One block: `task` is (pairs [(a, b, offset)], {pid: (kept idx, v, descriptors)})."""
    cv2.setNumThreads(1)
    pairs, kp = task
    out = []
    for a, b, off in pairs:
        n, ia, ib, dist, fit = match_pair(kp[a], kp[b])
        out.append((a, b, off, n, ia, ib, dist, fit))
    return out


class OrbMatchesStage(Stage):
    name = "orb_matches"
    depends_on = ("orb_blemishes",)
    table = "orb_matches"
    expensive = True
    cost = "80 min"
    config_exclude = {
        "ORB_WORKERS": "how many processes share the work; the output is the same",
    }

    def pending(self, conn: sqlite3.Connection) -> set[str]:
        film = film_ids(conn)
        if film is None:
            return {STAGE_SCOPED}
        todo = set(film) - db.done_ids(conn, self.name)
        if not db.table_exists(conn, "orb_matches") or not db.table_exists(conn, "orb_blemishes"):
            return todo or set(film)
        kept = dict(conn.execute("SELECT product_id, kept_digest FROM orb_blemishes"))
        stored: dict[str, set] = {}
        for a, b, off, ka, kb in conn.execute(
            "SELECT product_id, product_id_b, offset, kept_digest_a, kept_digest_b FROM orb_matches"
        ):
            ok = kept.get(a) == ka and kept.get(b) == kb
            stored.setdefault(a, set()).add((b, off) if ok else None)
        for pid, want in expected_pairs(film).items():
            if pid in todo:
                continue
            if stored.get(pid, set()) != set(want):
                todo.add(pid)
        return todo

    def run(self, conn: sqlite3.Connection) -> None:
        conn.execute(SCHEMA)
        db.assert_schema(conn, "orb_matches", COLUMNS)
        conn.commit()
        frames = film_frames(conn)
        by_id = {f.product_id: f for f in frames}
        film = [f.product_id for f in frames]
        want = expected_pairs(film)
        pending = self.pending(conn)
        todo = [f for f in frames if f.product_id in pending]
        print(f"[orb_matches] {len(frames)} film frames, {len(todo)} to match", flush=True)
        if not todo:
            return
        kept_rows = {r["product_id"]: r for r in conn.execute("SELECT * FROM orb_blemishes")}
        missing = [f.product_id for f in frames if f.product_id not in kept_rows]
        if missing:
            raise RuntimeError(f"orb_matches: {len(missing)} film frames have no orb_blemishes row")

        def prepared(pid: str):
            f: FilmFrame = by_id[pid]
            kp = load_keypoints(conn, pid)
            keep = kept_mask(kept_rows[pid]["kept"], len(kp))
            idx = np.flatnonzero(keep)
            return idx, orb.view_positions(kp.source_rc[idx], f.base), kp.descriptors[idx]

        blocks = [todo[k : k + BLOCK] for k in range(0, len(todo), BLOCK)]

        def task(block: list[FilmFrame]):
            pairs = [(f.product_id, b, off) for f in block for b, off in want[f.product_id]]
            needed = {p for a, b, _ in pairs for p in (a, b)}
            return pairs, {pid: prepared(pid) for pid in needed}

        sql = f"INSERT INTO orb_matches ({COLUMNS}) VALUES ({','.join('?' * 13)})"
        t0 = time.monotonic()
        done = 0
        ctx = multiprocessing.get_context("spawn")
        with ctx.Pool(config.ORB_WORKERS) as pool:
            # at most two blocks queued per worker, so the keypoints handed over stay small
            queue: deque = deque()
            pending_blocks = deque(blocks)
            while pending_blocks or queue:
                while pending_blocks and len(queue) < 2 * config.ORB_WORKERS:
                    block = pending_blocks.popleft()
                    queue.append((block, pool.apply_async(_work, (task(block),))))
                block, result = queue.popleft()
                rows = result.get()
                for f in block:
                    conn.execute("DELETE FROM orb_matches WHERE product_id = ?", (f.product_id,))
                for a, b, off, n, ia, ib, dist, fit in rows:
                    conn.execute(
                        sql,
                        (
                            a,
                            b,
                            off,
                            kept_rows[a]["kept_digest"],
                            kept_rows[b]["kept_digest"],
                            n,
                            orb.to_blob(ia, np.uint16),
                            orb.to_blob(ib, np.uint16),
                            orb.to_blob(dist, np.uint16),
                            fit.inliers,
                            _finite(fit.rot_deg),
                            _finite(fit.scale),
                            _finite(fit.spread_px),
                        ),
                    )
                for f in block:
                    db.mark_done(conn, self.name, f.product_id)
                conn.commit()
                done += len(block)
                print(
                    f"[orb_matches] {done}/{len(todo)} frames {time.monotonic() - t0:.0f}s",
                    flush=True,
                )


def _finite(x: float) -> float | None:
    return float(x) if np.isfinite(x) else None


def pair_view_positions(
    conn: sqlite3.Connection, row, base_a: Transform, base_b: Transform, cache: dict
) -> tuple[np.ndarray, np.ndarray]:
    """A stored pair's matches as view positions (v_a, v_b), from `orb_features`.

    `cache` maps product id -> source_rc, so a caller walking the film reads each
    frame's keypoints once.
    """
    for pid in (row["product_id"], row["product_id_b"]):
        if pid not in cache:
            cache[pid] = load_source_rc(conn, pid)
    ia = orb.from_blob(row["ia"], np.uint16).astype(np.int64)
    ib = orb.from_blob(row["ib"], np.uint16).astype(np.int64)
    va = orb.view_positions(cache[row["product_id"]][ia], base_a)
    vb = orb.view_positions(cache[row["product_id_b"]][ib], base_b)
    return va, vb
