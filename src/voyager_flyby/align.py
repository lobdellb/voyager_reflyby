"""The least-squares fits behind `rotation_fix` and `orb_solve` (turn 40). Pure: no DB.

Moved from the turn 37-39 trials (`src/orb_trial/step4_solve.py`,
`src/frame_checks/rotation.py`, `rotation_review.py`).

**Position solve.** One unknown `y` per film frame, in rotated canvas px. Three kinds
of equation, rows and columns solved separately but sharing one set of weights:

    y_j - y_i = d_ij      each usable link, weighted by trust
    y_p = pin             hand placements, with a very large weight
    y_i = cog target      a very small weight, so nothing drifts or floats away

reweighted (Cauchy, a scale that starts wide and tightens) so links that disagree
lose their influence.

**Rotation solve.** The same solver with one number per frame, `delta_i`, what to add
to the frame's scheduled rotation. Each believed similarity fit measures
`delta_i - delta_j`; a pull toward zero says the schedule is right unless the
images say otherwise. Errors are smoothed within each filter (the roll differs
between the filters of a colour sequence), episodes are runs of large error, and an
episode is applied only if it steadies the long axis of Saturn and its rings,
measured from pixels alone (the ring-axis gate).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np
import scipy.sparse as sp
from scipy.ndimage import median_filter
from scipy.sparse.csgraph import connected_components
from scipy.sparse.linalg import spsolve

from voyager_flyby import config
from voyager_flyby.placement import Transform

# --------------------------------------------------------------------------
# the solver
# --------------------------------------------------------------------------


@dataclass
class Links:
    """Usable links as parallel arrays: `y[j] - y[i] = d`."""

    i: np.ndarray
    j: np.ndarray
    d: np.ndarray  # (m, 2)
    weight: np.ndarray
    extra: dict = field(default_factory=dict)


@dataclass
class Result:
    y: np.ndarray  # (n, 2)
    robust_weight: np.ndarray  # one per link
    residual_px: np.ndarray  # one per link


def linear_solve(
    n: int,
    links: Links,
    robust: np.ndarray,
    anchors: dict[int, np.ndarray],
    prior: dict[int, np.ndarray],
    prior_weight: float,
) -> np.ndarray:
    """Build and solve the normal equations `(Aᵀ W A) y = Aᵀ W b` directly.

    Each link contributes a small graph-Laplacian block, so the matrix has one row
    per frame with only a handful of non-zero entries.
    """
    w = links.weight * robust
    rows = [links.i, links.j, links.i, links.j, np.arange(n)]
    cols = [links.i, links.j, links.j, links.i, np.arange(n)]
    vals = [w, w, -w, -w, np.full(n, config.ALIGN_RIDGE)]
    b = np.zeros((n, 2))
    np.add.at(b, links.i, -(w[:, None] * links.d))
    np.add.at(b, links.j, w[:, None] * links.d)
    for weight, targets in ((prior_weight, prior), (config.ALIGN_PIN_WEIGHT, anchors)):
        if not targets:
            continue
        idx = np.fromiter(targets, dtype=int, count=len(targets))
        rows.append(idx)
        cols.append(idx)
        vals.append(np.full(len(idx), weight))
        b[idx] += weight * np.array([targets[k] for k in idx])
    matrix = sp.csc_matrix(
        (np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(n, n)
    )
    return np.asarray(spsolve(matrix, b)).reshape(n, 2)


def solve(
    n: int,
    links: Links,
    anchors: dict[int, np.ndarray],
    prior: dict[int, np.ndarray],
    prior_weight: float = config.ALIGN_COG_LAMBDA,
    robust_schedule: tuple[float, ...] = config.ALIGN_ROBUST_C_SCHEDULE_PX,
    rounds_per_c: int = config.ALIGN_ROBUST_ROUNDS_PER_C,
) -> Result:
    """Weighted least squares, reweighted so links that disagree lose their influence.

    The Cauchy scale starts wide and tightens. Starting tight would let the first
    answer, which every bad link has pulled on, decide which links count as bad.
    """
    robust = np.ones(len(links.i))
    y = linear_solve(n, links, robust, anchors, prior, prior_weight)
    for c in robust_schedule:
        for _ in range(rounds_per_c):
            residual = np.linalg.norm(y[links.j] - y[links.i] - links.d, axis=1)
            robust = 1.0 / (1.0 + (residual / c) ** 2)
            y = linear_solve(n, links, robust, anchors, prior, prior_weight)
    residual = np.linalg.norm(y[links.j] - y[links.i] - links.d, axis=1)
    if robust_schedule:
        robust = 1.0 / (1.0 + (residual / robust_schedule[-1]) ** 2)
    return Result(y=y, robust_weight=robust, residual_px=residual)


def link_is_usable(n_inliers: int, n_runner_up: int) -> bool:
    """Enough agreeing matches, and clearly more than any group that disagrees."""
    return (
        n_inliers >= config.ALIGN_MIN_INLIERS
        and n_inliers >= config.ALIGN_MIN_INLIER_RATIO_OVER_RUNNER_UP * n_runner_up
    )


def link_weight(n_inliers: int) -> float:
    cap = config.ALIGN_INLIER_WEIGHT_SATURATES_AT
    return min(n_inliers, cap) / cap


# --------------------------------------------------------------------------
# the pinning review
# --------------------------------------------------------------------------


@dataclass
class Review:
    n_links: np.ndarray  # usable links per frame
    good_links: np.ndarray  # of those, with a final robust weight above ALIGN_GOOD_LINK_WEIGHT
    component: np.ndarray  # linked group over good links
    component_size: np.ndarray
    component_pinned: np.ndarray  # whether the frame's group holds a pin
    main_component: int  # the largest group
    pin_link_px: dict[int, float]  # pinned frame -> median final residual of its usable links
    kind: list[str | None]
    note: list[str | None]


def review(
    n: int,
    links: Links,
    result: Result,
    anchors: dict[int, np.ndarray],
    prior: dict[int, np.ndarray],
) -> Review:
    """Which frames are worth a hand pin, from one solve.

    Kinds, one per frame, first that applies:
    `pin_conflict` (a pinned frame where the film breaks: at least two of its usable
    links, and at least half, are off by more than ALIGN_REVIEW_PIN_CONFLICT_PX in
    the final solve, so either the pin or the frames around it are wrong -- the pin
    wins the fit, and its neighbours stay where their other links put them);
    `no_links` and `few_links` (unpinned, 0 or
    1..ALIGN_REVIEW_FEW_LINKS good links); `loose_group` (the middle frame of a
    group of at least two frames joined by good links, not the largest group, and
    holding no pin -- such a group can sit off as a block however well it is
    linked inside, and one pin moves all of it).
    """
    good = result.robust_weight > config.ALIGN_GOOD_LINK_WEIGHT
    n_links = np.zeros(n, dtype=int)
    good_links = np.zeros(n, dtype=int)
    for arr in (links.i, links.j):
        np.add.at(n_links, arr, 1)
        np.add.at(good_links, arr, good.astype(int))

    graph = sp.coo_matrix((np.ones(int(good.sum())), (links.i[good], links.j[good])), shape=(n, n))
    _, component = connected_components(graph, directed=False)
    sizes = np.bincount(component)
    pinned_groups = {int(component[p]) for p in anchors}
    main = int(np.argmax(sizes))

    pin_link_px = {}
    kind: list[str | None] = [None] * n
    note: list[str | None] = [None] * n
    for p in anchors:
        touching = (links.i == p) | (links.j == p)
        if not touching.any():
            continue
        residual = result.residual_px[touching]
        pin_link_px[p] = float(np.median(residual))
        off = int((residual > config.ALIGN_REVIEW_PIN_CONFLICT_PX).sum())
        if off >= 2 and 2 * off >= len(residual):
            kind[p] = "pin_conflict"
            note[p] = (
                f"{off} of {len(residual)} links disagree with the pin "
                f"(median {pin_link_px[p]:.0f} px)"
            )
    for k in range(n):
        if kind[k] is not None or k in anchors:
            continue
        if good_links[k] == 0:
            kind[k] = "no_links"
            note[k] = "no good links"
    for c in np.flatnonzero(sizes >= 2):
        if c == main or int(c) in pinned_groups:
            continue
        members = np.flatnonzero(component == c)
        middle = int(members[len(members) // 2])
        if kind[middle] is None:
            kind[middle] = "loose_group"
            note[middle] = (
                f"group of {len(members)} frames ({members[0]}-{members[-1]}) "
                "not joined to the rest; one pin moves all of it"
            )
    for k in range(n):
        if kind[k] is None and k not in anchors and good_links[k] <= config.ALIGN_REVIEW_FEW_LINKS:
            kind[k] = "few_links"
            note[k] = f"{good_links[k]} good link(s)"
    return Review(
        n_links=n_links,
        good_links=good_links,
        component=component,
        component_size=sizes[component],
        component_pinned=np.array([int(c) in pinned_groups for c in component]),
        main_component=main,
        pin_link_px=pin_link_px,
        kind=kind,
        note=note,
    )


# --------------------------------------------------------------------------
# the rotation solve
# --------------------------------------------------------------------------


@dataclass
class RotationSolve:
    raw: np.ndarray  # delta per frame, deg
    n_measurements: np.ndarray  # believed fits per frame that survived the robust weights
    supported: np.ndarray


def fit_is_believed(inliers: int, spread_px: float, scale: float) -> bool:
    return (
        inliers >= config.ROTFIX_MIN_INLIERS
        and spread_px >= config.ROTFIX_MIN_SPREAD_PX
        and abs(scale - 1.0) <= config.ROTFIX_MAX_SCALE_ERROR
    )


def solve_rotation(
    n: int, i: np.ndarray, j: np.ndarray, error_deg: np.ndarray, inliers: np.ndarray, prior_weight
) -> RotationSolve:
    """Robust least squares for `delta` from fits measuring `delta_i - delta_j`,
    on the position solver with the second axis left empty."""
    links = Links(
        i=i,
        j=j,
        d=np.stack([-error_deg, np.zeros_like(error_deg)], axis=1),  # y_j - y_i
        weight=np.minimum(inliers / config.ROTFIX_FIT_WEIGHT_SATURATES_AT, 1.0),
    )
    result = solve(
        n,
        links,
        {},
        {k: np.zeros(2) for k in range(n)},
        prior_weight=prior_weight,
        robust_schedule=config.ROTFIX_ROBUST_SCHEDULE_DEG,
        rounds_per_c=config.ROTFIX_ROUNDS_PER_C,
    )
    good = (result.robust_weight > 0.5).astype(int)
    counts = np.zeros(n, dtype=int)
    np.add.at(counts, i, good)
    np.add.at(counts, j, good)
    return RotationSolve(result.y[:, 0], counts, counts >= config.ROTFIX_MIN_LINKS)


def smooth_by_filter(delta: np.ndarray, supported: np.ndarray, filters: np.ndarray) -> np.ndarray:
    """Median-smooth within each filter, then fill unsupported frames from the same filter.

    Per filter: the roll differs between the filters of a colour sequence, by over 2
    degrees around frame 4200, and that pattern is the wobble being corrected.
    """
    out = np.zeros(len(delta))
    positions = np.arange(len(delta))
    for name in np.unique(filters):
        members = filters == name
        good = np.flatnonzero(members & supported)
        if not len(good):
            continue
        smoothed = median_filter(delta[good], size=config.ROTFIX_SMOOTH_FRAMES, mode="nearest")
        out[members] = np.interp(positions[members], good, smoothed)
    return out


def find_episodes(smoothed: np.ndarray, supported: np.ndarray) -> list[tuple[int, int]]:
    """Runs of supported frames whose error is large, merged across short gaps."""
    big = supported & (np.abs(smoothed) >= config.ROTFIX_FLAG_DEG)
    flagged = np.flatnonzero(big)
    if not len(flagged):
        return []
    runs, start, last = [], int(flagged[0]), int(flagged[0])
    for k in flagged[1:]:
        if k - last > config.ROTFIX_EPISODE_MERGE_GAP:
            runs.append((start, last))
            start = int(k)
        last = int(k)
    runs.append((start, last))
    return [(a, b) for a, b in runs if big[a : b + 1].sum() >= config.ROTFIX_EPISODE_MIN_FRAMES]


# --------------------------------------------------------------------------
# the ring-axis gate
# --------------------------------------------------------------------------


def place(image: np.ndarray, t: Transform, pane: int, fill: float = -1.0) -> np.ndarray:
    """A pane-sized render of the export canvas: `t`'s centre in the middle, zoomed
    and rotated as `export.place_on_canvas` places it (tested against it).

    Very reduced renders average the source down first so sky noise does not alias.
    """
    canvas = config.EXPORT_CANVAS_SIZE
    scale = pane / canvas
    half = canvas / 2.0
    th = np.radians(t.rotation_deg or 0.0)
    cos_t, sin_t = np.cos(th), np.sin(th)
    z = max(t.zoom, 1e-6)
    a = np.array(
        [
            [cos_t / (z * scale), -sin_t / (z * scale), t.center_col - (cos_t - sin_t) * half / z],
            [sin_t / (z * scale), cos_t / (z * scale), t.center_row - (sin_t + cos_t) * half / z],
        ]
    )
    factor = int(1.0 / (z * scale))
    source = image
    if factor >= 2:
        h, w = image.shape
        source = cv2.resize(image, (w // factor, h // factor), interpolation=cv2.INTER_AREA)
        a = a / factor
        a[:, 2] -= (factor - 1) / (2.0 * factor)
    return cv2.warpAffine(
        source,
        a,
        (pane, pane),
        flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=fill,
    )


def film_values(image: np.ndarray, p01: float, p99: float) -> np.ndarray:
    """0..1 brightness as in the film; -1 marks padding and dropouts."""
    image = image.astype(np.float32, copy=False)
    scaled = np.clip((image - p01) / max(p99 - p01, 1e-6), 0.0, 1.0)
    valid = (image != 0.0) & (image > config.NORMALIZE_PEDESTAL_FLOOR_DN)
    return np.where(valid, scaled, -1.0).astype(np.float32)


def long_axis_deg(pane: np.ndarray) -> tuple[float, float]:
    """(angle of the bright pixels' long axis in degrees, elongation). Second moments only."""
    bright = pane > max(0.25 * float(pane.max()), 1e-6)
    if bright.sum() < 200:
        return float("nan"), 0.0
    rows, cols = np.nonzero(bright)
    weights = pane[bright]
    cr, cc = np.average(rows, weights=weights), np.average(cols, weights=weights)
    drow, dcol = rows - cr, cols - cc
    mrr = np.average(drow * drow, weights=weights)
    mcc = np.average(dcol * dcol, weights=weights)
    mrc = np.average(drow * dcol, weights=weights)
    values = np.linalg.eigvalsh(np.array([[mcc, mrc], [mrc, mrr]]))
    angle = 0.5 * np.degrees(np.arctan2(2.0 * mrc, mcc - mrr))
    return float(angle), float(np.sqrt(values[1] / max(values[0], 1e-9)))


def touches_edge(pane: np.ndarray) -> bool:
    """Whether bright content runs off the pane, which skews the moments."""
    bright = pane > 0.25 * max(float(pane.max()), 1e-6)
    return bool(
        bright[:3].any() or bright[-3:].any() or bright[:, :3].any() or bright[:, -3:].any()
    )


def circular_median_axis(angles: np.ndarray) -> float:
    """The median of angles that wrap at 180 degrees."""
    z = np.exp(2j * np.radians(angles))
    return float(0.5 * np.degrees(np.arctan2(np.median(z.imag), np.median(z.real))))


def wrap_axis(angle):
    return (angle + 90.0) % 180.0 - 90.0


@dataclass(frozen=True)
class AxisMeasure:
    before: float  # long-axis angle at the scheduled rotation
    after: float  # at the corrected rotation
    usable: bool


def measure_axis(values: np.ndarray, at: Transform, delta_deg: float) -> AxisMeasure:
    """One frame's long axis before and after adding `delta_deg` to its rotation."""
    pane = config.ROTFIX_AXIS_PANE_PX
    a = np.maximum(place(values, at, pane), 0)
    b = np.maximum(
        place(values, at._replace(rotation_deg=(at.rotation_deg or 0.0) + delta_deg), pane), 0
    )
    ang_a, el_a = long_axis_deg(a)
    ang_b, _ = long_axis_deg(b)
    usable = el_a >= config.ROTFIX_AXIS_MIN_ELONGATION and not touches_edge(a)
    return AxisMeasure(ang_a, ang_b, bool(usable and np.isfinite(ang_a) and np.isfinite(ang_b)))


def axis_scatter(
    inside: list[AxisMeasure], context: list[AxisMeasure]
) -> tuple[float, float] | None:
    """(scatter before, scatter after) of the long axis over an episode's usable frames,
    around the corrected axis of the episode and its context; None if too few."""
    inside = [m for m in inside if m.usable]
    everything = inside + [m for m in context if m.usable]
    if len(inside) < config.ROTFIX_AXIS_MIN_FRAMES:
        return None
    guide = circular_median_axis(np.array([m.after for m in everything]))
    before = np.array([m.before for m in inside])
    after = np.array([m.after for m in inside])
    return float(wrap_axis(before - guide).std()), float(wrap_axis(after - guide).std())


def episode_accepted(scatter: tuple[float, float] | None) -> bool:
    if scatter is None:
        return False
    before, after = scatter
    return after <= (1.0 - config.ROTFIX_AXIS_MIN_CUT) * before
