"""The five miss indicators, one row per frame.

1. Image support    Pool matches from all neighbours. Does the solved position sit on a peak,
                    or do the matches agree on a different position, or on nothing?
2. Consistency      Are the frame's measured shifts in line with the solve (link residuals), and
                    with each other (loops: A->B plus B->C should equal A->C)?
3. Stability        Re-solve with random links and pins dropped. How far does the frame move?
4. Uncertainty      The error bar from the fit: the diagonal of (A^T W A)^-1, scaled by how well
                    the links actually fit.
5. Model fit        Is the scheduled rotation or zoom wrong, so that no shift could fix the frame?

They describe the ORB solve with pins at a chosen minimum inliers. Nothing here looks at the
film, `register`, or edge correlation.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from dataclasses import dataclass

import numpy as np
import pandas as pd
import scipy.sparse as sp
from scipy.sparse.linalg import splu
from scipy.spatial import cKDTree

from frame_checks import config, dense_matches, solving
from orb_trial import config as trial_config
from orb_trial import frames as fr
from orb_trial import step4_solve as trial_solve
from orb_trial import trial_db


def tolerance_px(zoom: float) -> float:
    """The trial's vote tolerance, so agreement means the same thing here."""
    return max(trial_config.VOTE_TOL_PX, trial_config.VOTE_TOL_PER_ZOOM * zoom)


# --- 1. image support ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Support:
    n_at: int  # matches agreeing with the solved position
    neighbours_at: int  # how many neighbouring frames they come from
    peak: int  # the most matches agreeing on any one position
    peak_neighbours: int
    peak_offset_px: float  # how far that position is from the solved one
    n_candidates: int
    contradicted: bool  # the matches agree on somewhere else


def support_metrics(
    candidates: np.ndarray, neighbours: np.ndarray, y0: np.ndarray, tol: float
) -> Support:
    """How a frame's pooled candidate positions sit around its solved position `y0`."""
    if len(candidates) == 0:
        return Support(0, 0, 0, 0, 0.0, 0, False)
    if len(candidates) > config.SUPPORT_MAX_CANDIDATES:
        stride = len(candidates) // config.SUPPORT_MAX_CANDIDATES + 1
        candidates, neighbours = candidates[::stride], neighbours[::stride]
    at = np.linalg.norm(candidates - y0, axis=1) < tol
    tree = cKDTree(candidates)
    counts = tree.query_ball_point(candidates, tol, return_length=True)
    seed = candidates[int(np.argmax(counts))]
    near = np.linalg.norm(candidates - seed, axis=1) < tol
    center = candidates[near].mean(axis=0)
    members = np.linalg.norm(candidates - center, axis=1) < tol
    peak, peak_neighbours = int(members.sum()), len(np.unique(neighbours[members]))
    offset = float(np.linalg.norm(center - y0))
    n_at = int(at.sum())
    contradicted = (
        offset > config.SUPPORT_OFF_PEAK_TOLS * tol
        and peak >= config.SUPPORT_MIN_PEAK
        and peak_neighbours >= config.SUPPORT_MIN_NEIGHBOURS
        and peak >= 2 * max(n_at, 1)
    )
    return Support(
        n_at,
        len(np.unique(neighbours[at])),
        peak,
        peak_neighbours,
        offset,
        len(candidates),
        contradicted,
    )


def stream_candidates(frames: list[fr.Frame], y: np.ndarray, wanted: set[int] | None = None):
    """Yields (frame index, candidates, neighbours) once a frame's pooled matches are complete.

    A match between i and j gives `y_j - y_i = R_j v_j - R_i v_i`, so a candidate for one frame
    from the other's solved position. Stored pairs arrive in order of i, and j is at most the
    largest offset beyond it, so a frame is complete once i has passed it.
    """
    pool: dict[int, list] = defaultdict(list)
    current = 0

    def flush(k: int):
        parts = pool.pop(k, [])
        if parts:
            c = np.concatenate([p[0] for p in parts])
            who = np.concatenate([np.full(len(p[0]), p[1]) for p in parts])
        else:
            c, who = np.zeros((0, 2)), np.zeros(0, dtype=int)
        return k, c, who

    for i, j, vi, vj in dense_matches.iter_chunks():
        while current < i:
            if wanted is None or current in wanted:
                yield flush(current)
            current += 1
        if not len(vi):
            continue
        if wanted is not None and i not in wanted and j not in wanted:
            continue
        shift = fr.to_rotated(vj.astype(np.float64), frames[j].base.rotation_deg) - fr.to_rotated(
            vi.astype(np.float64), frames[i].base.rotation_deg
        )
        if wanted is None or i in wanted:
            pool[i].append((y[j] - shift, j))
        if wanted is None or j in wanted:
            pool[j].append((y[i] + shift, i))
    while current < len(frames):
        if wanted is None or current in wanted:
            yield flush(current)
        current += 1


def plant_offset(idx: int, size: float) -> np.ndarray:
    """A displacement of `size` px in a direction fixed by the frame, so runs are reproducible."""
    angle = np.random.default_rng(config.PLANT_SEED + idx).uniform(0, 2 * np.pi)
    return size * np.array([np.cos(angle), np.sin(angle)])


def compute_support(
    frames: list[fr.Frame], y: np.ndarray, plants: set[int]
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Indicator 1 for every frame, plus the same frame moved by known amounts for `plants`."""
    rows, planted = [], []
    for k, c, who in stream_candidates(frames, y):
        tol = tolerance_px(frames[k].base.zoom)
        s = support_metrics(c, who, y[k], tol)
        rows.append({"idx": k, **s.__dict__})
        if k in plants:
            for size in config.PLANT_OFFSETS_PX:
                p = support_metrics(c, who, y[k] + plant_offset(k, size), tol)
                planted.append(
                    {
                        "idx": k,
                        "offset_px": size,
                        "tol_px": tol,
                        "base_n_at": s.n_at,
                        "base_peak": s.peak,
                        "n_at": p.n_at,
                        "contradicted": p.contradicted,
                    }
                )
        if k % 1000 == 0:
            print(f"[indicators] support {k}/{len(frames)}", flush=True)
    return pd.DataFrame(rows).set_index("idx"), pd.DataFrame(planted)


# --- 2. consistency -----------------------------------------------------------------------------


def usable_dense(pairs: pd.DataFrame) -> pd.DataFrame:
    return pairs[
        (pairs.vote_inliers >= trial_config.MIN_INLIERS)
        & (
            pairs.vote_inliers
            >= trial_config.MIN_INLIER_RATIO_OVER_RUNNER_UP * pairs.vote_runner_up
        )
    ]


def loop_errors(i: np.ndarray, j: np.ndarray, d: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Every loop a->b->c with links a-b, b-c and a-c: its three frames and its error in px."""
    lookup = {(int(a), int(b)): k for k, (a, b) in enumerate(zip(i, j, strict=True))}
    out_of = defaultdict(list)
    for a, b in lookup:
        out_of[a].append(b)
    frames_out, errors = [], []
    for a, firsts in out_of.items():
        for b in firsts:
            for c in out_of.get(b, ()):
                k = lookup.get((a, c))
                if k is None:
                    continue
                error = d[lookup[(a, b)]] + d[lookup[(b, c)]] - d[k]
                frames_out.append((a, b, c))
                errors.append(float(np.linalg.norm(error)))
    return np.array(frames_out, dtype=int).reshape(-1, 3), np.array(errors)


def consistency(n: int, i: np.ndarray, j: np.ndarray, d: np.ndarray, y: np.ndarray) -> pd.DataFrame:
    """Indicator 2. Residuals depend on the solve; loops do not."""
    residual = np.linalg.norm(y[j] - y[i] - d, axis=1)
    per_frame = [[] for _ in range(n)]
    for a, b, r in zip(i, j, residual, strict=True):
        per_frame[a].append(r)
        per_frame[b].append(r)
    loops, loop_error = loop_errors(i, j, d)
    per_loop = [[] for _ in range(n)]
    for tri, e in zip(loops, loop_error, strict=True):
        for k in tri:
            per_loop[k].append(e)
    rows = []
    for k in range(n):
        r, e = np.array(per_frame[k]), np.array(per_loop[k])
        rows.append(
            {
                "n_links": len(r),
                "median_residual_px": float(np.median(r)) if len(r) else np.nan,
                "bad_link_fraction": float((r > config.LOOP_BAD_PX).mean()) if len(r) else 0.0,
                "n_loops": len(e),
                "median_loop_px": float(np.median(e)) if len(e) else np.nan,
                "bad_loop_fraction": float((e > config.LOOP_BAD_PX).mean()) if len(e) else 0.0,
            }
        )
    return pd.DataFrame(rows)


def inconsistent(row) -> bool:
    return (
        row.n_links >= config.INCONSISTENT_MIN_COUNT
        and row.bad_link_fraction >= config.INCONSISTENT_FRACTION
    ) or (
        row.n_loops >= config.INCONSISTENT_MIN_COUNT
        and row.bad_loop_fraction >= config.INCONSISTENT_FRACTION
    )


# --- 3. stability -------------------------------------------------------------------------------


def subset(links: trial_solve.Links, keep: np.ndarray) -> trial_solve.Links:
    return trial_solve.Links(links.i[keep], links.j[keep], links.d[keep], links.weight[keep])


def bootstrap_rms(
    n: int, links: trial_solve.Links, pins: dict, prior: dict, y0: np.ndarray, rounds: int
) -> np.ndarray:
    """Root-mean-square movement from `y0`, over solves with random links and pins dropped."""
    rng = np.random.default_rng(config.BOOTSTRAP_SEED)
    total = np.zeros(n)
    for k in range(rounds):
        keep = rng.random(len(links.i)) < config.BOOTSTRAP_KEEP
        kept_pins = {i: t for i, t in pins.items() if rng.random() < config.PIN_KEEP}
        y = trial_solve.solve(n, subset(links, keep), kept_pins, prior).y
        total += ((y - y0) ** 2).sum(axis=1)
        if k % 20 == 0:
            print(f"[indicators] stability {k}/{rounds}", flush=True)
    return np.sqrt(total / rounds)


# --- 4. uncertainty -----------------------------------------------------------------------------


def normal_matrix(
    n: int, links: trial_solve.Links, robust: np.ndarray, pins: dict, prior: dict, cog_lambda: float
) -> sp.csc_matrix:
    """The same `A^T W A` the trial's solver builds."""
    w = links.weight * robust
    rows = [links.i, links.j, links.i, links.j, np.arange(n)]
    cols = [links.i, links.j, links.j, links.i, np.arange(n)]
    vals = [w, w, -w, -w, np.full(n, trial_config.RIDGE)]
    for targets, weight in ((prior, cog_lambda), (pins, trial_config.PIN_WEIGHT)):
        idx = np.fromiter(targets, dtype=int)
        rows.append(idx)
        cols.append(idx)
        vals.append(np.full(len(idx), weight))
    return sp.csc_matrix(
        (np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(n, n)
    )


def inverse_diagonal(matrix: sp.csc_matrix, batch: int = 256) -> np.ndarray:
    """The diagonal of the inverse, a batch of columns at a time so it stays small in memory."""
    lu = splu(matrix)
    n = matrix.shape[0]
    out = np.zeros(n)
    for start in range(0, n, batch):
        stop = min(start + batch, n)
        e = np.zeros((n, stop - start))
        e[np.arange(start, stop), np.arange(stop - start)] = 1.0
        out[start:stop] = lu.solve(e)[np.arange(start, stop), np.arange(stop - start)]
    return out


def position_sd(
    n: int, links: trial_solve.Links, result: trial_solve.Result, pins: dict, prior: dict
) -> tuple[np.ndarray, float]:
    """Indicator 4: error bar per frame in px, and the per-axis link noise it was scaled by."""
    matrix = normal_matrix(n, links, result.robust_weight, pins, prior, trial_config.COG_LAMBDA)
    w = links.weight * result.robust_weight
    # two axes per link, one unknown per frame per axis
    dof = max(2 * len(links.i) - 2 * n, 1)
    sigma2 = float((w * result.residual_px**2).sum()) / dof
    return np.sqrt(2.0 * sigma2 * np.maximum(inverse_diagonal(matrix), 0.0)), float(np.sqrt(sigma2))


# --- all together -------------------------------------------------------------------------------


def choose_plants(support_rows: int, n_frames: int) -> set[int]:
    rng = np.random.default_rng(config.PLANT_SEED)
    return set(int(i) for i in rng.choice(n_frames, min(support_rows, n_frames), replace=False))


def add_flags(table: pd.DataFrame) -> pd.DataFrame:
    t = table.copy()
    t["f1_contradicted"] = t.contradicted
    t["f1_unsupported"] = ~t.contradicted & (t.n_at < config.UNSUPPORTED_BELOW)
    t["f2_inconsistent"] = [inconsistent(r) for r in t.itertuples()]
    t["f3_unstable"] = t.bootstrap_rms_px >= config.UNSTABLE_PX
    t["f4_uncertain"] = t.position_sd_px >= config.UNCERTAIN_PX
    t["f5_rotation"] = t.rotation_error_deg.abs() >= config.ROTATION_FLAG_DEG
    flags = [
        "f1_contradicted",
        "f1_unsupported",
        "f2_inconsistent",
        "f3_unstable",
        "f4_uncertain",
        "f5_rotation",
    ]
    t["n_flags"] = t[flags].sum(axis=1)
    # A frame the images positively contradict outranks one that merely lacks evidence.
    t["miss_score"] = (
        3.0 * t.f1_contradicted
        + 2.0 * t.f2_inconsistent
        + t.f1_unsupported
        + t.f3_unstable
        + t.f4_uncertain
        + t.f5_rotation
        + np.clip(t.peak - t.n_at, 0, 100) / 1000.0
    )
    return t


def run(min_inliers: int = 8) -> None:
    conn = dense_matches.connect()
    frames = fr.load_frames()
    n = len(frames)
    trial_conn = trial_db.connect()
    solved = solving.solve_all_pins(frames, min_inliers, trial_conn)
    pins = trial_solve.pin_targets(frames)
    prior = trial_solve.cog_targets(frames)
    y = solved.y

    plants = choose_plants(config.PLANT_FRAMES, n)
    support, planted = compute_support(frames, y, plants)

    pairs = pd.read_sql("SELECT * FROM pairs", conn)
    dense = usable_dense(pairs)
    cons = consistency(
        n,
        dense.i.to_numpy(),
        dense.j.to_numpy(),
        dense[["d_row", "d_col"]].to_numpy(dtype=float),
        y,
    )
    rms = bootstrap_rms(n, solved.links, pins, prior, y, config.BOOTSTRAP_ROUNDS)
    settings = {
        "min_inliers_5": solving.solve_all_pins(frames, 5, trial_conn).y,
        "pull_x10": trial_solve.solve(
            n, solved.links, pins, prior, cog_lambda=trial_config.COG_LAMBDA * 10
        ).y,
        "pull_div10": trial_solve.solve(
            n, solved.links, pins, prior, cog_lambda=trial_config.COG_LAMBDA / 10
        ).y,
    }
    settings_move = np.max([np.linalg.norm(v - y, axis=1) for v in settings.values()], axis=0)
    sd, sigma = position_sd(n, solved.links, solved.result, pins, prior)
    print(f"[indicators] link noise per axis {sigma:.2f} px", flush=True)

    rotation = pd.read_sql(
        "SELECT idx, detect_delta_deg, n_measurements FROM rotation_solution", conn
    ).set_index("idx")
    supported = rotation.n_measurements.to_numpy() >= config.ROTATION_MIN_LINKS

    table = support.join(cons)
    table["bootstrap_rms_px"] = rms
    table["settings_move_px"] = settings_move
    table["position_sd_px"] = sd
    table["rotation_error_deg"] = rotation.detect_delta_deg.to_numpy()
    table["rotation_measured"] = supported
    scale = (
        pd.concat([pairs.set_index("i").fit_scale, pairs.set_index("j").fit_scale])
        .sub(1.0)
        .abs()
        .groupby(level=0)
        .median()
    )
    table["median_fit_scale_error"] = scale.reindex(table.index)
    table["pinned"] = [f.pin is not None for f in frames]
    table["good_links"] = solving.good_link_counts(n, solved)
    table["min_inliers"] = min_inliers
    table = add_flags(table)
    table.to_pickle(config.ROOT / f"indicators_min{min_inliers}.pkl")
    planted.to_pickle(config.ROOT / f"planted_position_min{min_inliers}.pkl")
    print(table.filter(like="f").filter(regex="^f[0-9]").sum().to_string(), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--min-inliers", type=int, default=8)
    run(parser.parse_args().min_inliers)
