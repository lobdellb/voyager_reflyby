"""Find stretches of film whose scheduled rotation is wrong, and correct them (turn 40).

Each believed similarity fit in `orb_matches` measures `delta_i - delta_j`, where
`delta` is what to add to a frame's scheduled rotation (`align.solve_rotation`). A
strong pull toward the schedule detects episodes (a weak one lets small biases add
up into false slow drifts); a weak one measures their size (a strong one shrinks
real errors). Errors are smoothed within each filter, since the roll differs
between the filters of a colour sequence.

**The ring-axis gate** (decided 2026-11-08): an episode is applied only if the
correction cuts the scatter of Saturn's and the rings' long axis, measured from
each frame's pixels alone, by at least ROTFIX_AXIS_MIN_CUT. On the turn 39 trial
links that kept frames 4163-4252 (1.19 -> 0.30 deg) and dropped seven false
episodes after frame 7800, where correcting made the axis worse.

Hand-set pin rotations are not used, so they stay an independent check; in the
film a pin that sets a rotation replaces this correction (`placement.compose`).
One row per film frame; the correction is 0 outside accepted episodes.
"""

from __future__ import annotations

import pickle
import sqlite3
from pathlib import Path

import numpy as np

from voyager_flyby import align, config, db, orb
from voyager_flyby.pipeline import LOCATION_REASON, STAGE_SCOPED, WholeFilmStage
from voyager_flyby.placement import Transform
from voyager_flyby.stages.ingest import pickle_path
from voyager_flyby.stages.orb_common import film_frames, frames_digest, pins, sql_digest

SCHEMA = """
CREATE TABLE IF NOT EXISTS rotation_fix (
  product_id          TEXT PRIMARY KEY,
  frame_index         INTEGER NOT NULL,
  raw_delta_deg       REAL,     -- the weak-pull solve, per frame
  n_measurements      INTEGER,  -- believed fits that survived the robust weights
  supported           INTEGER,
  detect_delta_deg    REAL,     -- the strong-pull solve, smoothed per filter
  smoothed_delta_deg  REAL,     -- the weak-pull solve, smoothed per filter
  episode_first_index INTEGER,  -- the detected episode the frame is in, if any
  applied_delta_deg   REAL NOT NULL,  -- added to the scheduled rotation in the film
  pin_delta_deg       REAL      -- a hand pin's rotation delta, for comparison only
);
CREATE TABLE IF NOT EXISTS rotation_fix_episodes (
  first_index       INTEGER PRIMARY KEY,
  last_index        INTEGER NOT NULL,
  first_product_id  TEXT NOT NULL,
  last_product_id   TEXT NOT NULL,
  n_frames          INTEGER NOT NULL,
  peak_delta_deg    REAL,
  axis_frames       INTEGER,  -- usable frames inside the episode for the ring-axis check
  axis_before_deg   REAL,     -- long-axis scatter at the scheduled rotation
  axis_after_deg    REAL,     -- and corrected
  accepted          INTEGER NOT NULL
)
"""

COLUMNS = (
    "product_id, frame_index, raw_delta_deg, n_measurements, supported, detect_delta_deg, "
    "smoothed_delta_deg, episode_first_index, applied_delta_deg, pin_delta_deg"
)
EPISODE_COLUMNS = (
    "first_index, last_index, first_product_id, last_product_id, n_frames, peak_delta_deg, "
    "axis_frames, axis_before_deg, axis_after_deg, accepted"
)

FITS_SQL = (
    "SELECT product_id, product_id_b, kept_digest_a, kept_digest_b, fit_inliers, fit_rot_deg, "
    "fit_scale, fit_spread_px FROM orb_matches ORDER BY product_id, product_id_b"
)

# frames either side of an episode whose (uncorrected) axis also sets the reference
AXIS_CONTEXT_FRAMES = 40


class RotationFixStage(WholeFilmStage):
    name = "rotation_fix"
    depends_on = ("orb_matches", "normalize", "cog")
    table = "rotation_fix"
    config_exclude = {
        "IMAGES_DIR": LOCATION_REASON,
        "SOURCE_FILES_DIR": LOCATION_REASON,  # reached only via stages.ingest (pickle_path)
    }

    def __init__(self, images_dir: Path | None = None):
        self.images_dir = Path(images_dir) if images_dir else config.IMAGES_DIR

    def inputs_digest(self, conn: sqlite3.Connection) -> str | None:
        fits = sql_digest(conn, "orb_matches", FITS_SQL)
        norm = sql_digest(
            conn, "histogram_norm", "SELECT product_id, p01, p99 FROM histogram_norm ORDER BY 1"
        )
        if fits is None or norm is None:
            return None
        try:
            frames = film_frames(conn)
        except RuntimeError:
            return None
        return orb.digest(frames_digest(frames), fits, norm)

    def run(self, conn: sqlite3.Connection) -> None:
        if not self.pending(conn):
            print("[rotation_fix] up to date", flush=True)
            return
        conn.executescript(SCHEMA)
        db.assert_schema(conn, "rotation_fix", COLUMNS)
        db.assert_schema(conn, "rotation_fix_episodes", EPISODE_COLUMNS)
        digest = self.inputs_digest(conn)
        if digest is None:
            raise RuntimeError("rotation_fix: orb_matches or histogram_norm is missing")
        frames = film_frames(conn)
        n = len(frames)
        index = {f.product_id: f.index for f in frames}
        rot = np.array([f.base.rotation_deg for f in frames])

        ii, jj, err, inl = [], [], [], []
        n_pairs = 0
        for r in conn.execute(FITS_SQL):
            n_pairs += 1
            i, j = index.get(r["product_id"]), index.get(r["product_id_b"])
            if i is None or j is None or r["fit_rot_deg"] is None:
                continue
            if not align.fit_is_believed(r["fit_inliers"], r["fit_spread_px"], r["fit_scale"]):
                continue
            ii.append(i)
            jj.append(j)
            err.append(orb.rotation_error(r["fit_rot_deg"], rot[i], rot[j]))
            inl.append(r["fit_inliers"])
        ii, jj = np.array(ii, dtype=int), np.array(jj, dtype=int)
        err, inl = np.array(err, dtype=float), np.array(inl, dtype=float)
        print(f"[rotation_fix] {len(ii)}/{n_pairs} similarity fits believed", flush=True)

        solved = align.solve_rotation(n, ii, jj, err, inl, config.ROTFIX_PRIOR_WEIGHT)
        detect = align.solve_rotation(n, ii, jj, err, inl, config.ROTFIX_DETECT_PRIOR_WEIGHT)
        filters = np.array([f.filter_name or "" for f in frames])
        smoothed = align.smooth_by_filter(solved.raw, solved.supported, filters)
        detect_smoothed = align.smooth_by_filter(detect.raw, detect.supported, filters)
        episodes = align.find_episodes(detect_smoothed, detect.supported)

        norm = {
            r["product_id"]: (r["p01"], r["p99"])
            for r in conn.execute("SELECT product_id, p01, p99 FROM histogram_norm")
        }
        applied = np.zeros(n)
        episode_of = [None] * n
        episode_rows = []
        for a, b in episodes:
            inside = [self._axis(frames[k], norm, smoothed[k]) for k in range(a, b + 1)]
            context = [
                self._axis(frames[k], norm, 0.0)
                for k in [
                    *range(max(0, a - AXIS_CONTEXT_FRAMES), a),
                    *range(b + 1, min(n, b + 1 + AXIS_CONTEXT_FRAMES)),
                ]
            ]
            scatter = align.axis_scatter(inside, context)
            accepted = align.episode_accepted(scatter)
            if accepted:
                applied[a : b + 1] = smoothed[a : b + 1]
            for k in range(a, b + 1):
                episode_of[k] = a
            peak = float(smoothed[a : b + 1][np.argmax(np.abs(smoothed[a : b + 1]))])
            episode_rows.append(
                (
                    a,
                    b,
                    frames[a].product_id,
                    frames[b].product_id,
                    b - a + 1,
                    peak,
                    sum(m.usable for m in inside),
                    scatter[0] if scatter else None,
                    scatter[1] if scatter else None,
                    int(accepted),
                )
            )
            print(
                f"[rotation_fix] episode {a}-{b}, peak {peak:+.2f} deg, axis scatter "
                + (f"{scatter[0]:.2f} -> {scatter[1]:.2f} deg" if scatter else "not measurable")
                + (": applied" if accepted else ": not applied"),
                flush=True,
            )

        pin = pins(conn)
        conn.execute("DELETE FROM rotation_fix")
        conn.execute("DELETE FROM rotation_fix_episodes")
        conn.executemany(
            f"INSERT INTO rotation_fix ({COLUMNS}) VALUES ({','.join('?' * 10)})",
            [
                (
                    f.product_id,
                    f.index,
                    float(solved.raw[f.index]),
                    int(solved.n_measurements[f.index]),
                    int(solved.supported[f.index]),
                    float(detect_smoothed[f.index]),
                    float(smoothed[f.index]),
                    episode_of[f.index],
                    float(applied[f.index]),
                    pin[f.product_id].rotation_delta_deg if f.product_id in pin else None,
                )
                for f in frames
            ],
        )
        conn.executemany(
            f"INSERT INTO rotation_fix_episodes ({EPISODE_COLUMNS}) VALUES ({','.join('?' * 10)})",
            episode_rows,
        )
        db.mark_done(conn, self.name, STAGE_SCOPED)
        db.record_inputs(conn, self.name, digest)
        conn.commit()
        print(
            f"[rotation_fix] {sum(r[-1] for r in episode_rows)}/{len(episode_rows)} episode(s) "
            f"applied, {int((applied != 0).sum())} frames corrected",
            flush=True,
        )

    def _axis(self, f, norm, delta_deg: float) -> align.AxisMeasure:
        """The frame's long axis before and after `delta_deg`, centred on its CoG."""
        with open(pickle_path(self.images_dir, f.product_id), "rb") as fh:
            image = pickle.load(fh)
        p01, p99 = norm[f.product_id]
        values = align.film_values(image, p01, p99)
        center = f.cog if f.cog is not None else (f.base.center_row, f.base.center_col)
        at = Transform(f.base.zoom, f.base.rotation_deg, center[0], center[1])
        return align.measure_axis(values, at, delta_deg)
