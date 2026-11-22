"""Step 3: measure one shift per frame pair, and keep every attempt, failures included.

For a pair (i, j): match descriptors, keep matches that pass the ratio test, turn each
into a candidate shift `d = w_j - w_i` in rotated canvas coordinates, and take the
largest group of candidates that agree. That group is the link's `inliers`; its mean is
the link's `d`, which is the number that reaches the least-squares fit.
"""

from __future__ import annotations

import hashlib
import math
import multiprocessing
import time

import cv2
import numpy as np

from orb_trial import config
from orb_trial import frames as fr
from orb_trial import step2_blemishes as blem
from orb_trial import trial_db as tdb
from orb_trial.step1_features import load_features

CHUNK = 100


def match_descriptors(da: np.ndarray, db: np.ndarray) -> list[tuple[int, int, float]]:
    """(index in a, index in b, distance) for matches that pass the ratio test."""
    if len(da) < 2 or len(db) < 2:
        return []
    norm = cv2.NORM_HAMMING if da.dtype == np.uint8 else cv2.NORM_L2
    out = []
    for pair in cv2.BFMatcher(norm).knnMatch(da, db, k=2):
        if len(pair) == 2 and pair[0].distance < config.RATIO * pair[1].distance:
            out.append((pair[0].queryIdx, pair[0].trainIdx, pair[0].distance))
    return out


def vote(shifts: np.ndarray, tol: float) -> np.ndarray:
    """Boolean mask of the largest group of shifts lying within `tol` of one member,
    tightened once around that group's mean. Deterministic, unlike RANSAC."""
    if not len(shifts):
        return np.zeros(0, dtype=bool)
    distances = np.linalg.norm(shifts[:, None, :] - shifts[None, :, :], axis=2)
    best = int(np.argmax((distances < tol).sum(axis=1)))
    members = distances[best] < tol
    center = shifts[members].mean(axis=0)
    return np.linalg.norm(shifts - center, axis=1) < tol


def fit_rotation_scale(a: np.ndarray, b: np.ndarray) -> tuple[float, float]:
    """The rotation (deg) and scale that best map points `a` onto `b`, both (row, col)."""
    za = (a[:, 1] + 1j * a[:, 0]) - (a[:, 1] + 1j * a[:, 0]).mean()
    zb = (b[:, 1] + 1j * b[:, 0]) - (b[:, 1] + 1j * b[:, 0]).mean()
    denom = float((np.abs(za) ** 2).sum())
    if denom < 1e-6:
        return float("nan"), float("nan")
    coeff = (np.conj(za) * zb).sum() / denom
    return math.degrees(np.angle(coeff)), float(np.abs(coeff))


def measure_link(fi: fr.Frame, fj: fr.Frame, ki: dict, kj: dict) -> tuple[dict, dict]:
    """Everything known about one pair. The second dict holds per-match detail for pictures."""
    t0 = time.perf_counter()
    tol = max(config.VOTE_TOL_PX, config.VOTE_TOL_PER_ZOOM * max(fi.base.zoom, fj.base.zoom))
    matches = match_descriptors(ki["descriptors"], kj["descriptors"])
    matches = sorted(matches, key=lambda m: m[2])[: config.MAX_VOTE_MATCHES]
    drot = (fj.base.rotation_deg - fi.base.rotation_deg + 180.0) % 360.0 - 180.0
    row = {
        "i": fi.index,
        "j": fj.index,
        "offset_frames": fj.index - fi.index,
        "n_kp_i": len(ki["v_rc"]),
        "n_kp_j": len(kj["v_rc"]),
        "n_matches": len(matches),
        "n_inliers": 0,
        "n_runner_up": 0,
        "tol_px": tol,
        "d_row": None,
        "d_col": None,
        "inlier_mad_px": None,
        "spread_px": None,
        "source_shift_px": None,
        "fit_rot_deg": None,
        "fit_scale": None,
        "base_drot_deg": drot,
        "base_dlogzoom": math.log(fj.base.zoom / fi.base.zoom),
        "same_camera": int(fi.camera == fj.camera),
        "same_filter": int(fi.filter_name == fj.filter_name),
    }
    detail = {"matches": matches, "inlier_mask": np.zeros(len(matches), dtype=bool)}
    if matches:
        ia = np.array([m[0] for m in matches])
        ib = np.array([m[1] for m in matches])
        wi = fr.to_rotated(ki["v_rc"][ia].astype(np.float64), fi.base.rotation_deg)
        wj = fr.to_rotated(kj["v_rc"][ib].astype(np.float64), fj.base.rotation_deg)
        shifts = wj - wi
        inliers = vote(shifts, tol)
        detail.update(inlier_mask=inliers, shifts=shifts)
        if inliers.any():
            d = shifts[inliers].mean(axis=0)
            far = np.linalg.norm(shifts - d, axis=1) > 4 * tol
            runner = vote(shifts[far], tol) if far.any() else np.zeros(0, dtype=bool)
            source_moves = kj["source_rc"][ib[inliers]] - ki["source_rc"][ia[inliers]]
            row.update(
                n_inliers=int(inliers.sum()),
                n_runner_up=int(runner.sum()),
                d_row=float(d[0]),
                d_col=float(d[1]),
                inlier_mad_px=float(np.median(np.linalg.norm(shifts[inliers] - d, axis=1))),
                spread_px=float(np.sqrt(wi[inliers].var(axis=0).sum())),
                source_shift_px=float(np.linalg.norm(np.median(source_moves, axis=0))),
            )
            if inliers.sum() >= 3:
                rot, scale = fit_rotation_scale(wi[inliers], wj[inliers])
                row.update(fit_rot_deg=rot, fit_scale=scale)
    row["seconds"] = time.perf_counter() - t0
    return row, detail


def load_clean_features(frame: fr.Frame, flagged: dict[str, np.ndarray]) -> dict:
    """A frame's keypoints without those on blemished source pixels."""
    k = load_features(frame.product_id)
    keep = ~blem.is_blemished(k["source_rc"], flagged[frame.camera])
    return {name: value[keep] for name, value in k.items()}


_FRAMES: list[fr.Frame] = []
_FLAGGED: dict[str, np.ndarray] = {}


def _init(frames: list[fr.Frame], flagged: dict[str, np.ndarray]) -> None:
    global _FRAMES, _FLAGGED
    _FRAMES, _FLAGGED = frames, flagged
    cv2.setNumThreads(1)


def _process_chunk(start: int) -> tuple[int, list[dict]]:
    cache: dict[int, dict] = {}

    def features(idx: int) -> dict:
        if idx not in cache:
            cache[idx] = load_clean_features(_FRAMES[idx], _FLAGGED)
        return cache[idx]

    rows = []
    for i in range(start, min(start + CHUNK, len(_FRAMES))):
        for offset in config.LINK_OFFSETS:
            j = i + offset
            if j < len(_FRAMES):
                rows.append(measure_link(_FRAMES[i], _FRAMES[j], features(i), features(j))[0])
        cache.pop(i, None)
    return start, rows


LINK_COLUMNS = (
    "i j offset_frames n_kp_i n_kp_j n_matches n_inliers n_runner_up tol_px d_row d_col "
    "inlier_mad_px spread_px source_shift_px fit_rot_deg fit_scale base_drot_deg base_dlogzoom "
    "same_camera same_filter seconds"
).split()


def run(limit: int | None = None) -> None:
    conn = tdb.connect()
    frames = fr.load_frames(limit=limit)
    flagged = {c: blem.load_flagged(c) for c in {f.camera for f in frames}}
    # links measured against another blemish map are stale, so they are measured again
    stamp = {c: hashlib.sha256(flagged[c].tobytes()).hexdigest() for c in sorted(flagged)}
    if tdb.get_info(conn, "links_blemish_stamp") != stamp:
        conn.execute("DELETE FROM links")
        conn.execute("DELETE FROM link_chunks_done")
        conn.commit()
        tdb.set_info(conn, "links_blemish_stamp", stamp)
    done = {r["start_i"] for r in conn.execute("SELECT start_i FROM link_chunks_done")}
    todo = [s for s in range(0, len(frames), CHUNK) if s not in done]
    print(f"[links] {len(frames)} frames, {len(todo)} chunks to do", flush=True)
    t0 = time.perf_counter()
    sql = (
        f"INSERT OR REPLACE INTO links ({','.join(LINK_COLUMNS)}) "
        f"VALUES ({','.join(':' + c for c in LINK_COLUMNS)})"
    )
    # spawn, not fork: a fork after OpenCV has started threads deadlocks the workers
    context = multiprocessing.get_context("spawn")
    with context.Pool(config.WORKERS, _init, (frames, flagged)) as pool:
        for n, (start, rows) in enumerate(pool.imap_unordered(_process_chunk, todo), 1):
            conn.executemany(sql, rows)
            conn.execute("INSERT OR REPLACE INTO link_chunks_done VALUES (?)", (start,))
            conn.commit()
            if n % 5 == 0:
                print(f"[links] {n}/{len(todo)} chunks {time.perf_counter() - t0:.0f}s", flush=True)
    print(f"[links] done in {time.perf_counter() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    run()
