"""Step 1: find keypoints in every frame.

Writes `features/<product_id>.npz` holding, for each keypoint: its zoom-only canvas
position `v_rc`, its source pixel `source_rc`, its strength, and its descriptor.
Already-written frames are skipped.
"""

from __future__ import annotations

import multiprocessing
import os
import time

import cv2
import numpy as np

from orb_trial import config
from orb_trial import frames as fr
from orb_trial import trial_db as tdb

MIN_ZOOM = 1e-6


def make_detector():
    if config.DETECTOR == "ORB":
        return cv2.ORB_create(nfeatures=config.MAX_FEATURES, fastThreshold=config.FAST_THRESHOLD)
    if config.DETECTOR == "SIFT":
        # No nfeatures: OpenCV's SIFT applies that cap before the mask, so the strongest points,
        # mostly outside the mask, use it up (one frame fell from 15,131 keypoints to 371).
        # `detect` applies the cap itself.
        return cv2.SIFT_create(
            sigma=config.SIFT_SIGMA,
            contrastThreshold=config.SIFT_CONTRAST_THRESHOLD,
            edgeThreshold=config.SIFT_EDGE_THRESHOLD,
        )
    raise ValueError(f"unknown detector {config.DETECTOR!r}")


def detect(view: fr.View, base) -> dict:
    """Keypoints for one view, in every coordinate system a later step wants."""
    detector = make_detector()
    keypoints = detector.detect(view.image, view.mask)
    if len(keypoints) > config.MAX_FEATURES:
        keypoints = sorted(keypoints, key=lambda k: -k.response)[: config.MAX_FEATURES]
    keypoints, descriptors = detector.compute(view.image, keypoints)
    n = len(keypoints)
    if n == 0 or descriptors is None:
        empty = np.zeros((0, 2), dtype=np.float32)
        return {
            "v_rc": empty,
            "source_rc": empty,
            "response": np.zeros(0, dtype=np.float32),
            "octave": np.zeros(0, dtype=np.int16),
            "descriptors": np.zeros((0, 32), dtype=np.uint8),
        }
    xy = np.array([k.pt for k in keypoints], dtype=np.float32)
    v_rc = np.stack([xy[:, 1] + view.origin_row, xy[:, 0] + view.origin_col], axis=1)
    z = max(base.zoom, MIN_ZOOM)
    source_rc = v_rc / z + np.array([base.center_row, base.center_col], dtype=np.float32)
    return {
        "v_rc": v_rc.astype(np.float32),
        "source_rc": source_rc.astype(np.float32),
        "response": np.array([k.response for k in keypoints], dtype=np.float32),
        "octave": np.array([k.octave & 0xFF for k in keypoints], dtype=np.int16),
        "descriptors": descriptors,
    }


def feature_path(product_id: str):
    return config.FEATURES_DIR / f"{product_id}.npz"


def load_features(product_id: str) -> dict:
    with np.load(feature_path(product_id)) as z:
        return {k: z[k] for k in z.files}


def _process(frame: fr.Frame) -> tuple:
    cv2.setNumThreads(config.FEATURE_CV_THREADS)
    t0 = time.perf_counter()
    image = fr.load_image(frame.product_id)
    view = fr.build_view(image, frame.base)
    found = detect(view, frame.base)
    # written to a temp name first, so a killed run cannot leave half a file behind
    path = feature_path(frame.product_id)
    tmp = path.with_suffix(".tmp.npz")
    np.savez(tmp, **found)
    os.replace(tmp, path)
    return (
        frame.index,
        len(found["v_rc"]),
        float((view.mask > 0).mean()),
        view.image.shape[0],
        view.image.shape[1],
        time.perf_counter() - t0,
    )


def store_frames(conn, frames: list[fr.Frame]) -> None:
    rows = []
    for f in frames:
        reg = f.register_delta or (None, None)
        pin = f.pin
        cog = f.cog or (None, None)
        rows.append(
            (
                f.index,
                f.product_id,
                f.image_time,
                f.camera,
                f.filter_name,
                f.base.zoom,
                f.base.rotation_deg,
                f.base.center_row,
                f.base.center_col,
                reg[0],
                reg[1],
                int(pin is not None),
                pin.center_row if pin else None,
                pin.center_col if pin else None,
                pin.rotation_delta_deg if pin else None,
                pin.scale_factor if pin else None,
                cog[0],
                cog[1],
            )
        )
    conn.executemany(f"INSERT OR REPLACE INTO frames VALUES ({','.join('?' * 18)})", rows)
    conn.commit()


def run(limit: int | None = None) -> None:
    config.FEATURES_DIR.mkdir(parents=True, exist_ok=True)
    conn = tdb.connect()
    stored = tdb.get_info(conn, "fingerprint")
    if stored is not None and stored != config.fingerprint():
        raise SystemExit(
            f"features were made with other settings: {stored}.\n"
            f"Delete {config.ROOT} to start over, or put the settings back."
        )
    tdb.set_info(conn, "fingerprint", config.fingerprint())
    frames = fr.load_frames(limit=limit)
    store_frames(conn, frames)
    done = {r["idx"] for r in conn.execute("SELECT idx FROM features")}
    todo = [f for f in frames if not (f.index in done and feature_path(f.product_id).exists())]
    print(f"[features] {len(frames)} frames, {len(todo)} to do", flush=True)
    t0 = time.perf_counter()
    with multiprocessing.get_context("spawn").Pool(config.FEATURE_WORKERS) as pool:
        for n, row in enumerate(pool.imap_unordered(_process, todo, chunksize=8), 1):
            conn.execute("INSERT OR REPLACE INTO features VALUES (?,?,?,?,?,?)", row)
            if n % 200 == 0:
                conn.commit()
                print(f"[features] {n}/{len(todo)} {time.perf_counter() - t0:.0f}s", flush=True)
    conn.commit()
    print(f"[features] done in {time.perf_counter() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    run()
