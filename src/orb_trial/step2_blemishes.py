"""Step 2: find source pixels where keypoints keep recurring, whatever the scene.

A tiny spot that yields keypoints in far more frames than the pixels around it belongs
to the camera (a blemish, reseau residue) rather than the sky. Such points would match
each other at "the camera did not move", which is a confident wrong answer. A broad hump
is not a blemish: that is Saturn, which stays in much the same part of the frame all
mission. Output per camera: the count map as an array and a PNG, and the flagged bins.
"""

from __future__ import annotations

import cv2
import numpy as np
from scipy.ndimage import median_filter

from orb_trial import config
from orb_trial import frames as fr
from orb_trial import trial_db as tdb
from orb_trial.step1_features import load_features

SOURCE_SIZE = 1000


def n_bins() -> int:
    return SOURCE_SIZE // config.BLEMISH_BIN_PX + 2


def bin_indices(source_rc: np.ndarray) -> np.ndarray:
    """The (row, col) bin of each source position, clipped into the map."""
    return np.clip((source_rc / config.BLEMISH_BIN_PX).astype(int), 0, n_bins() - 1)


def count_map(per_frame_source_rc: list[np.ndarray]) -> np.ndarray:
    """How many frames had at least one keypoint in each bin."""
    counts = np.zeros((n_bins(), n_bins()), dtype=np.int32)
    for source_rc in per_frame_source_rc:
        if len(source_rc):
            b = bin_indices(source_rc)
            hit = np.zeros(counts.shape, dtype=bool)
            hit[b[:, 0], b[:, 1]] = True
            counts += hit
    return counts


def flag_bins(counts: np.ndarray, n_frames: int) -> np.ndarray:
    """Bins that are both common and a sharp spike over their neighbourhood's median."""
    local = median_filter(counts, size=config.BLEMISH_NEIGHBOURHOOD_BINS, mode="nearest")
    common = counts >= max(3, config.BLEMISH_MIN_FRAME_FRACTION * n_frames)
    return common & (counts >= config.BLEMISH_OVER_NEIGHBOURHOOD * np.maximum(local, 1))


def is_blemished(source_rc: np.ndarray, flagged: np.ndarray) -> np.ndarray:
    if not len(source_rc):
        return np.zeros(0, dtype=bool)
    b = bin_indices(source_rc)
    return flagged[b[:, 0], b[:, 1]]


def map_path(camera: str):
    return config.BLEMISH_DIR / f"{camera}.npz"


def load_flagged(camera: str) -> np.ndarray:
    with np.load(map_path(camera)) as z:
        return z["flagged"]


def run(limit: int | None = None) -> None:
    config.BLEMISH_DIR.mkdir(parents=True, exist_ok=True)
    conn = tdb.connect()
    frames = fr.load_frames(limit=limit)
    for camera in sorted({f.camera for f in frames}):
        chosen = [f for f in frames if f.camera == camera]
        positions = [load_features(f.product_id)["source_rc"] for f in chosen]
        counts = count_map(positions)
        flagged = flag_bins(counts, len(chosen))
        total = sum(len(p) for p in positions)
        hit = sum(int(is_blemished(p, flagged).sum()) for p in positions)
        np.savez(map_path(camera), counts=counts, flagged=flagged)
        conn.execute(
            "INSERT OR REPLACE INTO blemish_stats VALUES (?,?,?,?,?)",
            (camera, len(chosen), int(flagged.sum()), total, hit),
        )
        conn.commit()
        # brighter = more frames; red = flagged and ignored from here on
        scaled = np.clip(counts / max(counts.max(), 1) * 255, 0, 255).astype(np.uint8)
        picture = cv2.cvtColor(scaled, cv2.COLOR_GRAY2BGR)
        picture[flagged] = (0, 0, 255)
        big = cv2.resize(picture, None, fx=3, fy=3, interpolation=cv2.INTER_NEAREST)
        cv2.imwrite(str(config.BLEMISH_DIR / f"{camera}.png"), big)
        print(
            f"[blemishes] {camera}: {len(chosen)} frames, {int(flagged.sum())} bins flagged, "
            f"{hit}/{total} keypoints ignored",
            flush=True,
        )


if __name__ == "__main__":
    run()
