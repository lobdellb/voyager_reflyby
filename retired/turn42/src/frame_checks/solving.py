"""The ORB solve at any minimum-inlier setting, in memory. Nothing is written to the trial."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from orb_trial import config as trial_config
from orb_trial import frames as fr
from orb_trial import step4_solve as trial_solve
from orb_trial import trial_db
from voyager_flyby import placement


@dataclass
class Solved:
    min_inliers: int
    links: trial_solve.Links
    result: trial_solve.Result
    y: np.ndarray  # (n, 2)


def load_links(conn, min_inliers: int) -> trial_solve.Links:
    """Stored links filtered at `min_inliers`, leaving the trial's own setting as it was."""
    saved = trial_config.MIN_INLIERS
    trial_config.MIN_INLIERS = min_inliers
    try:
        links, _ = trial_solve.load_links(conn)
    finally:
        trial_config.MIN_INLIERS = saved
    return links


def solve_all_pins(frames: list[fr.Frame], min_inliers: int, conn=None) -> Solved:
    conn = conn or trial_db.connect()
    links = load_links(conn, min_inliers)
    pins = trial_solve.pin_targets(frames)
    prior = trial_solve.cog_targets(frames)
    result = trial_solve.solve(len(frames), links, pins, prior)
    return Solved(min_inliers, links, result, result.y)


def placements_from_y(frames: list[fr.Frame], y: np.ndarray) -> list[placement.Transform]:
    """A Transform per frame, the same way the trial builds them. A pinned frame takes its pin."""
    out = []
    for f in frames:
        if f.pin is not None:
            out.append(placement.compose(f.base, None, f.pin))
        else:
            x = fr.from_rotated(y[f.index], f.base.rotation_deg)
            row, col = fr.center_from_x(x, f.base)
            out.append(f.base._replace(center_row=row, center_col=col))
    return out


def good_link_counts(n: int, solved: Solved) -> np.ndarray:
    good = solved.result.robust_weight > trial_config.GOOD_LINK_WEIGHT
    counts = np.zeros(n, dtype=int)
    np.add.at(counts, solved.links.i, good.astype(int))
    np.add.at(counts, solved.links.j, good.astype(int))
    return counts
