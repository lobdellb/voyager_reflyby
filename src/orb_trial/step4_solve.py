"""Step 4: the least-squares fit over all frames.

One unknown placement `y` per frame. Three kinds of equation, each row and column
solved separately but sharing one set of weights:

    y_j - y_i = d_ij      each usable link, weighted by trust
    y_p = pin             hand placements, with a very large weight
    y_i = cog target      a very small weight, so nothing drifts or floats away

`solve` is pure and holds all the mathematics; `run` loads inputs and stores results.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np
import scipy.sparse as sp
from scipy.sparse.csgraph import connected_components
from scipy.sparse.linalg import spsolve

from orb_trial import config
from orb_trial import frames as fr
from orb_trial import trial_db as tdb


@dataclass
class Result:
    y: np.ndarray  # (n, 2), rotated canvas px
    robust_weight: np.ndarray  # one per link
    residual_px: np.ndarray  # one per link


@dataclass
class Links:
    """Usable links as parallel arrays."""

    i: np.ndarray
    j: np.ndarray
    d: np.ndarray  # (m, 2)
    weight: np.ndarray
    extra: dict = field(default_factory=dict)


def _linear_solve(
    n: int,
    links: Links,
    robust: np.ndarray,
    anchors: dict[int, np.ndarray],
    prior: dict[int, np.ndarray],
    cog_lambda: float,
) -> np.ndarray:
    """Build and solve the normal equations `(Aᵀ W A) y = Aᵀ W b` directly.

    Each link contributes a small graph-Laplacian block, so the matrix has one row per
    frame with only a handful of non-zero entries.
    """
    w = links.weight * robust
    rows = np.concatenate([links.i, links.j, links.i, links.j, np.arange(n)])
    cols = np.concatenate([links.i, links.j, links.j, links.i, np.arange(n)])
    vals = np.concatenate([w, w, -w, -w, np.full(n, config.RIDGE)])
    b = np.zeros((n, 2))
    np.add.at(b, links.i, -(w[:, None] * links.d))
    np.add.at(b, links.j, w[:, None] * links.d)

    extra_r, extra_v = [], []
    for idx, target in prior.items():
        extra_r.append(idx)
        extra_v.append(cog_lambda)
        b[idx] += cog_lambda * target
    for idx, target in anchors.items():
        extra_r.append(idx)
        extra_v.append(config.PIN_WEIGHT)
        b[idx] += config.PIN_WEIGHT * target
    rows = np.concatenate([rows, np.array(extra_r, dtype=int)])
    cols = np.concatenate([cols, np.array(extra_r, dtype=int)])
    vals = np.concatenate([vals, np.array(extra_v, dtype=float)])
    matrix = sp.csc_matrix((vals, (rows, cols)), shape=(n, n))
    return np.asarray(spsolve(matrix, b))


def solve(
    n: int,
    links: Links,
    anchors: dict[int, np.ndarray],
    prior: dict[int, np.ndarray],
    cog_lambda: float = config.COG_LAMBDA,
    robust_schedule: tuple[float, ...] = config.ROBUST_C_SCHEDULE_PX,
    rounds_per_c: int = config.ROBUST_ROUNDS_PER_C,
) -> Result:
    """Weighted least squares, reweighted so links that disagree lose their influence.

    The Cauchy scale starts wide and tightens. Starting tight would let the first answer,
    which every bad link has pulled on, decide which links count as bad.
    """
    robust = np.ones(len(links.i))
    y = _linear_solve(n, links, robust, anchors, prior, cog_lambda)
    for c in robust_schedule:
        for _ in range(rounds_per_c):
            residual = np.linalg.norm(y[links.j] - y[links.i] - links.d, axis=1)
            robust = 1.0 / (1.0 + (residual / c) ** 2)
            y = _linear_solve(n, links, robust, anchors, prior, cog_lambda)
    residual = np.linalg.norm(y[links.j] - y[links.i] - links.d, axis=1)
    if robust_schedule:
        robust = 1.0 / (1.0 + (residual / robust_schedule[-1]) ** 2)
    return Result(y=y, robust_weight=robust, residual_px=residual)


def why_unused(row) -> str | None:
    """Why a measured link does not reach the fit, or None if it does."""
    if row["n_inliers"] < config.MIN_INLIERS:
        return "too_few_inliers"
    if row["n_inliers"] < config.MIN_INLIER_RATIO_OVER_RUNNER_UP * row["n_runner_up"]:
        return "ambiguous"
    return None


def base_weight(n_inliers: int) -> float:
    return min(n_inliers, config.INLIER_WEIGHT_SATURATES_AT) / config.INLIER_WEIGHT_SATURATES_AT


def load_links(conn) -> tuple[Links, list]:
    all_rows = conn.execute("SELECT * FROM links ORDER BY i, j").fetchall()
    usable = [r for r in all_rows if why_unused(r) is None]
    links = Links(
        i=np.array([r["i"] for r in usable], dtype=int),
        j=np.array([r["j"] for r in usable], dtype=int),
        d=np.array([[r["d_row"], r["d_col"]] for r in usable], dtype=float).reshape(-1, 2),
        weight=np.array([base_weight(r["n_inliers"]) for r in usable], dtype=float),
    )
    return links, all_rows


def pin_targets(frames: list[fr.Frame]) -> dict[int, np.ndarray]:
    """Every pin as a `y`. Pin rotation and scale deltas are ignored by the solve."""
    out = {}
    for f in frames:
        if f.pin is not None:
            x = fr.x_from_center((f.pin.center_row, f.pin.center_col), f.base)
            out[f.index] = fr.to_rotated(x, f.base.rotation_deg)
    return out


def cog_targets(frames: list[fr.Frame]) -> dict[int, np.ndarray]:
    out = {}
    for f in frames:
        if f.cog is not None:
            out[f.index] = fr.to_rotated(fr.x_from_center(f.cog, f.base), f.base.rotation_deg)
    return out


def fold_of(indices: list[int]) -> dict[int, int]:
    """A reproducible split of pinned frames into folds."""
    rng = np.random.default_rng(config.FOLD_SEED)
    shuffled = rng.permutation(sorted(indices))
    return {int(idx): k % config.N_FOLDS for k, idx in enumerate(shuffled)}


def variants(pins: dict[int, np.ndarray]) -> dict[str, dict]:
    """Each named solve: which pins it may see, and how it is set up."""
    folds = fold_of(list(pins))
    out: dict[str, dict] = {
        "no_pins": {"anchors": {}},
        "all_pins": {"anchors": pins},
        "all_pins_no_robust": {"anchors": pins, "robust_schedule": ()},
    }
    for k in range(config.N_FOLDS):
        out[f"fold_{k}"] = {
            "anchors": {i: t for i, t in pins.items() if folds[i] != k},
            "held_out": sorted(i for i in pins if folds[i] == k),
        }
    for lam in config.LAMBDA_SWEEP:
        out[f"no_pins_lambda_{lam:g}"] = {"anchors": {}, "cog_lambda": lam}
    return out


def store(conn, name: str, frames, links: Links, all_rows, spec, result: Result, secs) -> None:
    n = len(frames)
    conn.execute("DELETE FROM solutions WHERE variant = ?", (name,))
    conn.execute("DELETE FROM link_results WHERE variant = ?", (name,))

    graph = sp.coo_matrix((np.ones(len(links.i)), (links.i, links.j)), shape=(n, n))
    n_components, component = connected_components(graph, directed=False)

    good = result.robust_weight > config.GOOD_LINK_WEIGHT
    counts = {
        "n": np.zeros(n, dtype=int),
        "good": np.zeros(n, dtype=int),
        "max": np.zeros(n, dtype=float),
    }
    for arr in (links.i, links.j):
        np.add.at(counts["n"], arr, 1)
        np.add.at(counts["good"], arr, good.astype(int))
        np.maximum.at(counts["max"], arr, result.residual_px)

    rows = []
    for f in frames:
        y = result.y[f.index]
        x = fr.from_rotated(y, f.base.rotation_deg)
        center = fr.center_from_x(x, f.base)
        rows.append(
            (
                name,
                f.index,
                float(y[0]),
                float(y[1]),
                float(x[0]),
                float(x[1]),
                center[0],
                center[1],
                int(counts["n"][f.index]),
                int(counts["good"][f.index]),
                int(counts["n"][f.index] - counts["good"][f.index]),
                float(counts["max"][f.index]),
                int(component[f.index]),
            )
        )
    conn.executemany(f"INSERT INTO solutions VALUES ({','.join('?' * 13)})", rows)

    # the two headline variants keep a row for every attempted link, used or not
    if name in ("no_pins", "all_pins"):
        lookup = {
            (int(a), int(b)): k for k, (a, b) in enumerate(zip(links.i, links.j, strict=True))
        }
        out = []
        for r in all_rows:
            k = lookup.get((r["i"], r["j"]))
            if k is None:
                out.append((name, r["i"], r["j"], 0, why_unused(r), None, None, None))
            else:
                out.append(
                    (
                        name,
                        r["i"],
                        r["j"],
                        1,
                        None,
                        float(links.weight[k]),
                        float(result.robust_weight[k]),
                        float(result.residual_px[k]),
                    )
                )
        conn.executemany("INSERT INTO link_results VALUES (?,?,?,?,?,?,?,?)", out)

    conn.execute(
        "INSERT OR REPLACE INTO solve_summary VALUES (?,?,?,?,?,?)",
        (
            name,
            len(links.i),
            int(n_components),
            int((counts["n"] == 0).sum()),
            secs,
            ",".join(map(str, spec.get("held_out", []))),
        ),
    )
    conn.commit()


def run(limit: int | None = None) -> None:
    conn = tdb.connect()
    frames = fr.load_frames(limit=limit)
    links, all_rows = load_links(conn)
    pins = pin_targets(frames)
    prior = cog_targets(frames)
    print(f"[solve] {len(frames)} frames, {len(links.i)}/{len(all_rows)} links usable", flush=True)
    for name, spec in variants(pins).items():
        t0 = time.perf_counter()
        kwargs = {k: spec[k] for k in ("cog_lambda", "robust_schedule") if k in spec}
        result = solve(len(frames), links, spec["anchors"], prior, **kwargs)
        secs = time.perf_counter() - t0
        store(conn, name, frames, links, all_rows, spec, result, secs)
        print(
            f"[solve] {name}: {secs:.1f}s, median residual "
            f"{np.median(result.residual_px):.2f} px, "
            f"rejected {(result.robust_weight <= config.GOOD_LINK_WEIGHT).mean():.1%}",
            flush=True,
        )


if __name__ == "__main__":
    run()
