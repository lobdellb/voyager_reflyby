"""Do the indicators notice errors we know are there?

Three experiments, each on many frames far enough apart not to affect each other:

Moved frames (indicator 1): already run inside `indicators.py`. A frame is moved by a known amount
    with its matches left alone. Does the image support notice?
Wrong links (indicator 2): half of a frame's links get a known error, as a bad match might. Does
    the frame move, and does consistency flag it?
Deleted links (indicators 3 and 4): a well-linked frame loses nearly all its links. Its old
    position is the best guess at the truth, so how far it moves is a real error. Do stability
    and uncertainty predict that?

The answers say how sensitive each indicator can be. They are not hit rates on real misses, and
real misses may look different.
"""

from __future__ import annotations

import argparse

import numpy as np
import pandas as pd

from frame_checks import config, dense_matches, indicators, solving
from orb_trial import frames as fr
from orb_trial import step4_solve as trial_solve
from orb_trial import trial_db

SPACING = 40  # frames between planted frames, more than the longest link


def spaced_candidates(eligible: np.ndarray, rng: np.random.Generator, wanted: int) -> list[int]:
    """Up to `wanted` eligible frames, at least SPACING apart."""
    chosen: list[int] = []
    for i in rng.permutation(np.flatnonzero(eligible)):
        if all(abs(int(i) - c) >= SPACING for c in chosen):
            chosen.append(int(i))
            if len(chosen) == wanted:
                break
    return sorted(chosen)


def wrong_links(
    frames, solved, dense: pd.DataFrame, chosen: list[int], size: float
) -> pd.DataFrame:
    """Add a known error to half of each chosen frame's links, in the solve and the dense set."""
    n = len(frames)
    pins = trial_solve.pin_targets(frames)
    prior = trial_solve.cog_targets(frames)
    links = solved.links
    d = links.d.copy()
    dense_d = dense[["d_row", "d_col"]].to_numpy(dtype=float).copy()
    di, dj = dense.i.to_numpy(), dense.j.to_numpy()

    def corrupt(i_arr, j_arr, values, frame):
        touching = np.flatnonzero((i_arr == frame) | (j_arr == frame))
        picked = touching[::2]
        error = indicators.plant_offset(frame, size)
        # the same error in the frame's own coordinates, whichever end of the link it is
        values[picked] += np.where((i_arr[picked] == frame)[:, None], -error, error)

    for f in chosen:
        corrupt(links.i, links.j, d, f)
        corrupt(di, dj, dense_d, f)
    planted = trial_solve.Links(links.i, links.j, d, links.weight)
    y = trial_solve.solve(n, planted, pins, prior).y
    table = indicators.consistency(n, di, dj, dense_d, y)
    base = indicators.consistency(
        n, di, dj, dense[["d_row", "d_col"]].to_numpy(dtype=float), solved.y
    )
    rows = []
    for f in chosen:
        rows.append(
            {
                "idx": f,
                "offset_px": size,
                "moved_px": float(np.linalg.norm(y[f] - solved.y[f])),
                "flagged": indicators.inconsistent(table.loc[f]),
                "flagged_before": indicators.inconsistent(base.loc[f]),
            }
        )
    return pd.DataFrame(rows)


def deleted_links(frames, solved, chosen: list[int], keep: int) -> pd.DataFrame:
    """Leave each chosen frame `keep` links. Compare the error bars with how far it really moved."""
    n = len(frames)
    pins = trial_solve.pin_targets(frames)
    prior = trial_solve.cog_targets(frames)
    links = solved.links
    mask = np.ones(len(links.i), dtype=bool)
    for f in chosen:
        touching = np.flatnonzero((links.i == f) | (links.j == f))
        # keep the longest links, the worst case, and never anything to another chosen frame
        ordered = touching[np.argsort(-np.abs(links.j[touching] - links.i[touching]))]
        mask[ordered[keep:]] = False
    thinned = indicators.subset(links, mask)
    result = trial_solve.solve(n, thinned, pins, prior)
    sd, _ = indicators.position_sd(n, thinned, result, pins, prior)
    rms = indicators.bootstrap_rms(n, thinned, pins, prior, result.y, 30)
    return pd.DataFrame(
        [
            {
                "idx": f,
                "kept_links": keep,
                "real_error_px": float(np.linalg.norm(result.y[f] - solved.y[f])),
                "sd_px": float(sd[f]),
                "rms_px": float(rms[f]),
            }
            for f in chosen
        ]
    )


def run(min_inliers: int = 8) -> None:
    conn = dense_matches.connect()
    frames = fr.load_frames()
    n = len(frames)
    solved = solving.solve_all_pins(frames, min_inliers, trial_db.connect())
    table = pd.read_pickle(config.ROOT / f"indicators_min{min_inliers}.pkl")
    dense = indicators.usable_dense(pd.read_sql("SELECT * FROM pairs", conn))
    rng = np.random.default_rng(config.PLANT_SEED)
    # frames currently sound, so that what happens next is down to the planted error
    sound = (
        (table.good_links.to_numpy() >= 8)
        & ~table.pinned.to_numpy()
        & (table.n_flags.to_numpy() == 0)
    )
    chosen = spaced_candidates(sound, rng, config.PLANT_FRAMES)
    print(f"[planted] {len(chosen)} sound frames at least {SPACING} apart", flush=True)
    wrong = pd.concat(
        [wrong_links(frames, solved, dense, chosen, s) for s in config.PLANT_OFFSETS_PX]
    )
    wrong.to_pickle(config.ROOT / f"planted_wrong_links_min{min_inliers}.pkl")
    print("[planted] wrong links done", flush=True)
    deleted = pd.concat([deleted_links(frames, solved, chosen, k) for k in (0, 1, 2)])
    deleted.to_pickle(config.ROOT / f"planted_deleted_links_min{min_inliers}.pkl")
    print(f"[planted] done on {n} frames", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--min-inliers", type=int, default=8)
    run(parser.parse_args().min_inliers)
