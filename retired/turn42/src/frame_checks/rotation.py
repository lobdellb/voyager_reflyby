"""Find frames whose scheduled rotation is wrong, and correct them.

Same idea as the trial's position solve, with one number per frame. `delta_i` is what to add to
frame i's scheduled rotation. Each similarity fit measures a difference between two of them:

    delta_i - delta_j = measured relative rotation - scheduled relative rotation

A weak pull toward zero says the schedule is right unless the images say otherwise. Hand-set pin
rotations are not used, so they can check the answer. Only frames in a detected episode are
changed; everywhere else the schedule stands.

With rotations corrected, the matches already on disk are voted on again, since the vote assumes
the rotation, and the position solve is rerun.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np
import pandas as pd
from scipy.ndimage import median_filter

from frame_checks import config, dense_matches, solving
from orb_trial import config as trial_config
from orb_trial import frames as fr
from orb_trial import step3_links as trial_links
from orb_trial import step4_solve as trial_solve
from orb_trial import trial_db
from voyager_flyby import placement

SCHEMA = """
CREATE TABLE IF NOT EXISTS rotation_solution (
    idx INTEGER PRIMARY KEY, raw_delta_deg REAL, n_measurements INTEGER, supported INTEGER,
    in_episode INTEGER, applied_delta_deg REAL, pin_delta_deg REAL, detect_delta_deg REAL
);
CREATE TABLE IF NOT EXISTS rotation_episodes (
    first_idx INTEGER PRIMARY KEY, last_idx INTEGER, n_frames INTEGER, peak_delta_deg REAL,
    first_time TEXT, last_time TEXT
);
CREATE TABLE IF NOT EXISTS revotes (
    i INTEGER, j INTEGER, inliers_before INTEGER, inliers_after INTEGER,
    runner_up_after INTEGER, d_row REAL, d_col REAL, PRIMARY KEY (i, j)
);
"""


@dataclass
class RotationSolve:
    raw: np.ndarray
    n_measurements: np.ndarray
    supported: np.ndarray


def usable_fits(pairs: pd.DataFrame) -> pd.DataFrame:
    """The similarity fits worth believing."""
    return pairs[
        (pairs.fit_inliers >= config.MIN_ROTATION_INLIERS)
        & (pairs.fit_spread_px >= config.MIN_ROTATION_SPREAD_PX)
        & ((pairs.fit_scale - 1.0).abs() <= config.MAX_ROTATION_SCALE_ERROR)
    ]


def solve_rotation(
    n: int, fits: pd.DataFrame, prior_weight: float = config.ROTATION_PRIOR_WEIGHT
) -> RotationSolve:
    """Robust least squares for `delta`, on the trial's solver with the second axis left empty."""
    error = fits.rot_error_deg.to_numpy()
    links = trial_solve.Links(
        i=fits.i.to_numpy(),
        j=fits.j.to_numpy(),
        d=np.stack([-error, np.zeros_like(error)], axis=1),  # y_j - y_i = delta_j - delta_i
        weight=np.minimum(fits.fit_inliers.to_numpy() / 50.0, 1.0),
    )
    result = trial_solve.solve(
        n,
        links,
        {},
        {i: np.zeros(2) for i in range(n)},
        cog_lambda=prior_weight,
        robust_schedule=config.ROTATION_ROBUST_SCHEDULE_DEG,
        rounds_per_c=config.ROTATION_ROUNDS_PER_C,
    )
    good = result.robust_weight > 0.5
    counts = np.zeros(n, dtype=int)
    np.add.at(counts, links.i, good.astype(int))
    np.add.at(counts, links.j, good.astype(int))
    return RotationSolve(result.y[:, 0], counts, counts >= config.ROTATION_MIN_LINKS)


def smooth_by_filter(delta: np.ndarray, supported: np.ndarray, filters: np.ndarray) -> np.ndarray:
    """Median-smooth within each filter, then fill unsupported frames from the same filter.

    Smoothing has to be per filter. The roll differs between the filters of a colour sequence, by
    over 2 degrees around frame 4200, and that pattern is the wobble being corrected. Smoothing
    across filters would erase it.
    """
    out = np.zeros(len(delta))
    positions = np.arange(len(delta))
    for name in np.unique(filters):
        members = filters == name
        good = np.flatnonzero(members & supported)
        if not len(good):
            continue
        smoothed = median_filter(delta[good], size=config.DELTA_SMOOTH_FRAMES, mode="nearest")
        out[members] = np.interp(positions[members], good, smoothed)
    return out


def find_episodes(smoothed: np.ndarray, supported: np.ndarray) -> list[tuple[int, int]]:
    """Runs of supported frames whose error is large, merged across short gaps."""
    flagged = np.flatnonzero(supported & (np.abs(smoothed) >= config.ROTATION_FLAG_DEG))
    if not len(flagged):
        return []
    runs, start, last = [], int(flagged[0]), int(flagged[0])
    for i in flagged[1:]:
        if i - last > config.EPISODE_MERGE_GAP:
            runs.append((start, last))
            start = int(i)
        last = int(i)
    runs.append((start, last))
    return [
        (a, b)
        for a, b in runs
        if (supported[a : b + 1] & (np.abs(smoothed[a : b + 1]) >= config.ROTATION_FLAG_DEG)).sum()
        >= config.EPISODE_MIN_FRAMES
    ]


def corrected_frames(frames: list[fr.Frame], applied: np.ndarray) -> list[fr.Frame]:
    """Frames with corrected rotation. A rotation you set by hand on a pin beats the measurement,
    and is moved into the base so that it is not added twice."""
    out = []
    for f in frames:
        pin = f.pin
        if pin is not None and abs(pin.rotation_delta_deg) > 0.01:
            rotation = f.base.rotation_deg + pin.rotation_delta_deg
            pin = pin._replace(rotation_delta_deg=0.0)
        else:
            rotation = f.base.rotation_deg + float(applied[f.index])
        out.append(replace(f, base=f.base._replace(rotation_deg=rotation), pin=pin))
    return out


def revote(frames: list[fr.Frame], changed: np.ndarray, conn) -> pd.DataFrame:
    """Vote again on stored matches, for pairs touching a frame whose rotation changed."""
    rows = []
    wanted = set(trial_config.LINK_OFFSETS)
    for i, j, vi, vj in dense_matches.iter_chunks():
        if j - i not in wanted or not (changed[i] or changed[j]) or not len(vi):
            continue
        fi, fj = frames[i], frames[j]
        tol = max(
            trial_config.VOTE_TOL_PX,
            trial_config.VOTE_TOL_PER_ZOOM * max(fi.base.zoom, fj.base.zoom),
        )
        shifts = fr.to_rotated(vj.astype(np.float64), fj.base.rotation_deg) - fr.to_rotated(
            vi.astype(np.float64), fi.base.rotation_deg
        )
        inliers = trial_links.vote(shifts, tol)
        if not inliers.any():
            rows.append((i, j, 0, 0, None, None))
            continue
        d = shifts[inliers].mean(axis=0)
        far = np.linalg.norm(shifts - d, axis=1) > 4 * tol
        runner = int(trial_links.vote(shifts[far], tol).sum()) if far.any() else 0
        rows.append((i, j, int(inliers.sum()), runner, float(d[0]), float(d[1])))
    before = {
        (r[0], r[1]): r[2] for r in conn.execute("SELECT i, j, vote_inliers FROM pairs").fetchall()
    }
    conn.execute("DELETE FROM revotes")
    conn.executemany(
        "INSERT INTO revotes VALUES (?,?,?,?,?,?,?)",
        [(i, j, before.get((i, j), 0), inl, run, a, b) for i, j, inl, run, a, b in rows],
    )
    conn.commit()
    return pd.read_sql("SELECT * FROM revotes", conn)


def links_with_revotes(trial_conn, revotes: pd.DataFrame) -> trial_solve.Links:
    """The trial's links, with rows for re-voted pairs replaced, under the same acceptance rule."""
    rows = {(r["i"], r["j"]): dict(r) for r in trial_conn.execute("SELECT * FROM links")}
    for r in revotes.itertuples():
        row = rows.get((r.i, r.j))
        if row is not None:
            row.update(
                n_inliers=r.inliers_after,
                n_runner_up=r.runner_up_after or 0,
                d_row=r.d_row,
                d_col=r.d_col,
            )
    usable = [r for _, r in sorted(rows.items()) if trial_solve.why_unused(r) is None]
    return trial_solve.Links(
        i=np.array([r["i"] for r in usable], dtype=int),
        j=np.array([r["j"] for r in usable], dtype=int),
        d=np.array([[r["d_row"], r["d_col"]] for r in usable], dtype=float).reshape(-1, 2),
        weight=np.array([trial_solve.base_weight(r["n_inliers"]) for r in usable], dtype=float),
    )


def load_applied(conn, n: int) -> np.ndarray:
    applied = np.zeros(n)
    for r in conn.execute("SELECT idx, applied_delta_deg FROM rotation_solution"):
        applied[r[0]] = r[1]
    return applied


def placements_after(frames: list[fr.Frame], conn, trial_conn) -> list[placement.Transform]:
    """Placements with rotation corrected and positions re-solved. Used by the review."""
    applied = load_applied(conn, len(frames))
    fixed = corrected_frames(frames, applied)
    links = links_with_revotes(trial_conn, pd.read_sql("SELECT * FROM revotes", conn))
    pins = trial_solve.pin_targets(fixed)
    result = trial_solve.solve(len(fixed), links, pins, trial_solve.cog_targets(fixed))
    return solving.placements_from_y(fixed, result.y)


def run() -> None:
    conn = dense_matches.connect()
    conn.executescript(SCHEMA)
    frames = fr.load_frames()
    n = len(frames)
    pairs = pd.read_sql("SELECT * FROM pairs", conn)
    fits = usable_fits(pairs)
    print(f"[rotation] {len(fits)}/{len(pairs)} similarity fits believed", flush=True)

    solved = solve_rotation(n, fits)
    detect = solve_rotation(n, fits, config.ROTATION_DETECT_PRIOR_WEIGHT)
    filters = np.array([f.filter_name for f in frames])
    smoothed = smooth_by_filter(solved.raw, solved.supported, filters)
    detect_smoothed = smooth_by_filter(detect.raw, detect.supported, filters)
    episodes = find_episodes(detect_smoothed, detect.supported)
    in_episode = np.zeros(n, dtype=bool)
    for a, b in episodes:
        in_episode[a : b + 1] = True
    applied = np.where(in_episode, smoothed, 0.0)

    conn.execute("DROP TABLE rotation_solution")
    conn.executescript(SCHEMA)
    conn.execute("DELETE FROM rotation_episodes")
    conn.executemany(
        "INSERT INTO rotation_solution VALUES (?,?,?,?,?,?,?,?)",
        [
            (
                f.index,
                float(solved.raw[f.index]),
                int(solved.n_measurements[f.index]),
                int(solved.supported[f.index]),
                int(in_episode[f.index]),
                float(applied[f.index]),
                None if f.pin is None else f.pin.rotation_delta_deg,
                float(detect_smoothed[f.index]),
            )
            for f in frames
        ],
    )
    for a, b in episodes:
        peak = float(smoothed[a : b + 1][np.argmax(np.abs(smoothed[a : b + 1]))])
        conn.execute(
            "INSERT INTO rotation_episodes VALUES (?,?,?,?,?,?)",
            (a, b, b - a + 1, peak, frames[a].image_time[:16], frames[b].image_time[:16]),
        )
        print(f"[rotation] episode {a}-{b}, peak {peak:+.1f} deg", flush=True)
    conn.commit()

    fixed = corrected_frames(frames, applied)
    changed = np.array(
        [
            abs(g.base.rotation_deg - f.base.rotation_deg) > 1e-6
            for f, g in zip(frames, fixed, strict=True)
        ]
    )
    revotes = revote(fixed, changed, conn)
    trial_conn = trial_db.connect()
    links = links_with_revotes(trial_conn, revotes)
    old = solving.load_links(trial_conn, trial_config.MIN_INLIERS)
    print(f"[rotation] usable links {len(old.i)} -> {len(links.i)}", flush=True)


if __name__ == "__main__":
    run()
