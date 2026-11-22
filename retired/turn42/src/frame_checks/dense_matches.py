"""Every frame against many neighbours, keeping the raw matches.

For each pair this stores the ratio-test matches and two measurements of the same matches:

- the trial's vote, which trusts the scheduled rotation and finds one shift;
- a similarity fit (RANSAC on rotation + scale + shift), which assumes no rotation at all, so it
  can see a wrong rotation that would make the vote fail.

Rotation convention: `v_j = s R(theta) v_i + t` for zoom-only positions `v`, where `R` is
`frames.rotation_matrix`. If the schedule is right, `theta = rot_i - rot_j`.
"""

from __future__ import annotations

import argparse
import math
import multiprocessing
import sqlite3
import time

import cv2
import numpy as np

from frame_checks import config
from orb_trial import config as trial_config
from orb_trial import frames as fr
from orb_trial import step2_blemishes as blem
from orb_trial import step3_links as trial_links

CHUNK = 200
SCHEMA = """
CREATE TABLE IF NOT EXISTS pairs (
    i INTEGER, j INTEGER, offset_frames INTEGER, n_matches INTEGER,
    vote_inliers INTEGER, vote_runner_up INTEGER, d_row REAL, d_col REAL,
    fit_inliers INTEGER, fit_rot_deg REAL, fit_scale REAL, fit_spread_px REAL,
    scheduled_rot_deg REAL, rot_error_deg REAL,
    PRIMARY KEY (i, j)
);
CREATE TABLE IF NOT EXISTS chunks_done (start_i INTEGER PRIMARY KEY);
"""


def connect() -> sqlite3.Connection:
    config.ROOT.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH, timeout=120)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def wrap_deg(angle: float | np.ndarray) -> float | np.ndarray:
    return (angle + 180.0) % 360.0 - 180.0


def fit_similarity(v_a: np.ndarray, v_b: np.ndarray) -> tuple[int, float, float, float]:
    """(inliers, rotation deg, scale, inlier spread px) for `v_b = s R(theta) v_a + t`."""
    if len(v_a) < 3:
        return 0, float("nan"), float("nan"), float("nan")
    cv2.setRNGSeed(config.BOOTSTRAP_SEED)
    # OpenCV works in (x, y) = (col, row)
    m, mask = cv2.estimateAffinePartial2D(
        v_a[:, ::-1].astype(np.float32),
        v_b[:, ::-1].astype(np.float32),
        method=cv2.RANSAC,
        ransacReprojThreshold=config.RANSAC_TOL_PX,
        maxIters=config.RANSAC_ROUNDS,
        confidence=0.999,
        refineIters=10,
    )
    if m is None:
        return 0, float("nan"), float("nan"), float("nan")
    keep = mask.ravel().astype(bool)
    # x' = a x - b y, y' = b x + a y is, on (row, col), [[a, b], [-b, a]]: rotation_matrix(-phi)
    theta = -math.degrees(math.atan2(m[1, 0], m[0, 0]))
    scale = float(np.hypot(m[0, 0], m[1, 0]))
    spread = float(np.sqrt(v_a[keep].var(axis=0).sum()))
    return int(keep.sum()), theta, scale, spread


def rotation_error(theta: float, rot_i: float, rot_j: float) -> float:
    """Measured minus scheduled relative rotation. Equals `delta_i - delta_j`, where `delta` is
    what has to be added to a frame's scheduled rotation to make it right."""
    return float(wrap_deg(theta - (rot_i - rot_j)))


def measure(
    fi: fr.Frame, fj: fr.Frame, ki: dict, kj: dict
) -> tuple[tuple, np.ndarray, np.ndarray, np.ndarray]:
    """One pair: its table row, plus the matches as (positions in i, positions in j, distances)."""
    row, detail = trial_links.measure_link(fi, fj, ki, kj)
    matches = detail["matches"]
    if matches:
        ia = np.array([m[0] for m in matches])
        ib = np.array([m[1] for m in matches])
        vi, vj = ki["v_rc"][ia], kj["v_rc"][ib]
        dist = np.array([m[2] for m in matches], dtype=np.uint16)
    else:
        vi = vj = np.zeros((0, 2), dtype=np.float32)
        dist = np.zeros(0, dtype=np.uint16)
    inl, theta, scale, spread = fit_similarity(vi, vj)
    rot_i, rot_j = fi.base.rotation_deg, fj.base.rotation_deg
    err = rotation_error(theta, rot_i, rot_j) if inl else float("nan")
    return (
        (
            fi.index,
            fj.index,
            fj.index - fi.index,
            len(matches),
            row["n_inliers"],
            row["n_runner_up"],
            row["d_row"],
            row["d_col"],
            inl,
            theta,
            scale,
            spread,
            float(wrap_deg(rot_i - rot_j)),
            err,
        ),
        vi,
        vj,
        dist,
    )


_FRAMES: list[fr.Frame] = []
_FLAGGED: dict[str, np.ndarray] = {}


def _init(frames: list[fr.Frame], flagged: dict[str, np.ndarray]) -> None:
    global _FRAMES, _FLAGGED
    _FRAMES, _FLAGGED = frames, flagged
    cv2.setNumThreads(1)


def chunk_path(start: int):
    return config.MATCHES_DIR / f"{start:05d}.npz"


def _process(start: int) -> tuple[int, list[tuple]]:
    n = len(_FRAMES)
    cache: dict[int, dict] = {}

    def features(k: int) -> dict:
        if k not in cache:
            cache[k] = trial_links.load_clean_features(_FRAMES[k], _FLAGGED)
        return cache[k]

    rows, a_i, a_j, a_vi, a_vj, a_d, a_n = [], [], [], [], [], [], []
    for i in range(start, min(start + CHUNK, n)):
        for off in config.DENSE_OFFSETS:
            j = i + off
            if j >= n:
                continue
            row, vi, vj, dist = measure(_FRAMES[i], _FRAMES[j], features(i), features(j))
            rows.append(row)
            a_i.append(i)
            a_j.append(j)
            a_n.append(len(dist))
            a_vi.append(vi)
            a_vj.append(vj)
            a_d.append(dist)
        cache.pop(i, None)
    tmp = chunk_path(start).with_suffix(".tmp.npz")
    np.savez(
        tmp,
        i=np.array(a_i, dtype=np.int32),
        j=np.array(a_j, dtype=np.int32),
        n=np.array(a_n, dtype=np.int32),
        vi=np.concatenate(a_vi) if a_vi else np.zeros((0, 2), dtype=np.float32),
        vj=np.concatenate(a_vj) if a_vj else np.zeros((0, 2), dtype=np.float32),
        dist=np.concatenate(a_d) if a_d else np.zeros(0, dtype=np.uint16),
    )
    tmp.replace(chunk_path(start))
    return start, rows


def run(start: int = 0, stop: int | None = None) -> None:
    config.MATCHES_DIR.mkdir(parents=True, exist_ok=True)
    conn = connect()
    frames = fr.load_frames()
    done = {r[0] for r in conn.execute("SELECT start_i FROM chunks_done")}
    last = len(frames) if stop is None else min(stop, len(frames))
    todo = [s for s in range(start - start % CHUNK, last, CHUNK) if s not in done]
    flagged = {cam: blem.load_flagged(cam) for cam in ("NAC", "WAC")}
    print(f"[dense] {len(todo)} chunks to do, trial detector {trial_config.DETECTOR}", flush=True)
    t0 = time.perf_counter()
    ctx = multiprocessing.get_context("spawn")
    with ctx.Pool(config.WORKERS, _init, (frames, flagged)) as pool:
        for k, (start, rows) in enumerate(pool.imap_unordered(_process, todo), 1):
            conn.executemany(f"INSERT OR REPLACE INTO pairs VALUES ({','.join('?' * 14)})", rows)
            conn.execute("INSERT OR REPLACE INTO chunks_done VALUES (?)", (start,))
            conn.commit()
            print(f"[dense] {k}/{len(todo)} {time.perf_counter() - t0:.0f}s", flush=True)


def iter_chunks():
    """Yields (i, j, vi, vj) for every stored pair, in file order."""
    for path in sorted(config.MATCHES_DIR.glob("*.npz")):
        if path.name.endswith(".tmp.npz"):
            continue
        with np.load(path) as z:
            ends = np.cumsum(z["n"])
            starts = ends - z["n"]
            vi, vj = z["vi"], z["vj"]
            for k, (i, j) in enumerate(zip(z["i"], z["j"], strict=True)):
                yield int(i), int(j), vi[starts[k] : ends[k]], vj[starts[k] : ends[k]]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", type=int, default=0)
    parser.add_argument("--stop", type=int)
    args = parser.parse_args()
    run(args.start, args.stop)
