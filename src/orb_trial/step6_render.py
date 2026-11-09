"""Step 6: look at the pixels.

Renders every frame under each placement at reduced size, scores how well each frame
lines up with the previous one, and writes two side-by-side videos. `place` reproduces
the geometry of `export.place_on_canvas`, which `tests/test_orb_trial.py` checks.
"""

from __future__ import annotations

import shutil
import subprocess
import time

import cv2
import numpy as np

from orb_trial import config
from orb_trial import frames as fr
from orb_trial import trial_db as tdb
from voyager_flyby import placement

VIDEOS = {
    f"film_vs_{config.TAG}_all_pins.mp4": ("film_final", config.PLACEMENT_ALL_PINS),
    f"register_vs_{config.TAG}_no_pins.mp4": ("register_only", config.PLACEMENT_NO_PINS),
}
LABELS = {
    "film_final": "current film (register + pins)",
    config.PLACEMENT_ALL_PINS: f"{config.DETECTOR} solve + pins",
    "register_only": "register, no pins",
    config.PLACEMENT_NO_PINS: f"{config.DETECTOR} solve, no pins",
}


def place(image: np.ndarray, t: placement.Transform, pane: int, fill: float = -1.0) -> np.ndarray:
    """A pane-sized render of a canvas: `t`'s centre at the middle, zoomed and rotated.

    Very reduced renders average the source down first so sky noise does not alias.
    """
    scale = pane / config.CANVAS
    half = config.CANVAS / 2.0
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


def display_values(image: np.ndarray, p01: float, p99: float) -> np.ndarray:
    """0..1 display brightness, with -1 marking pixels that are not scene."""
    scaled = np.clip((image - p01) / max(p99 - p01, 1e-6), 0.0, 1.0) ** config.RENDER_GAMMA
    return np.where(fr.valid_mask(image), scaled, -1.0).astype(np.float32)


def _corr(a: np.ndarray, b: np.ndarray) -> float:
    a = a - a.mean()
    b = b - b.mean()
    denom = float(np.sqrt((a * a).sum() * (b * b).sum()))
    return float((a * b).sum() / denom) if denom > 1e-9 else float("nan")


def edges(pane: np.ndarray) -> np.ndarray:
    filled = np.where(pane >= 0, pane, 0.0).astype(np.float32)
    return cv2.magnitude(cv2.Sobel(filled, cv2.CV_32F, 1, 0), cv2.Sobel(filled, cv2.CV_32F, 0, 1))


def score_pair(a: np.ndarray, b: np.ndarray) -> tuple[float, float, float]:
    """(brightness correlation, edge correlation, overlap) over pixels valid in both."""
    both = (a >= 0) & (b >= 0)
    overlap = float(both.mean())
    if both.sum() < 100:
        return float("nan"), float("nan"), overlap
    return _corr(a[both], b[both]), _corr(edges(a)[both], edges(b)[both]), overlap


def placements_for_film(frames: list[fr.Frame]) -> list[placement.Transform]:
    return [placement.compose(f.base, f.register_delta, f.pin) for f in frames]


def solved_placements(conn, frames: list[fr.Frame], variant: str) -> list[placement.Transform]:
    """One solve variant as a Transform per frame. With pins, a pinned frame takes its pin whole."""
    rows = conn.execute(
        "SELECT idx, center_row, center_col FROM solutions WHERE variant = ?", (variant,)
    )
    centers = {r["idx"]: (r["center_row"], r["center_col"]) for r in rows}
    chosen = []
    for f in frames:
        if variant == "all_pins" and f.pin is not None:
            chosen.append(placement.compose(f.base, None, f.pin))
        else:
            row, col = centers[f.index]
            chosen.append(f.base._replace(center_row=row, center_col=col))
    return chosen


def placements_for(conn, frames: list[fr.Frame]) -> dict[str, list[placement.Transform]]:
    """Every placement being compared, as a Transform per frame."""
    out: dict[str, list[placement.Transform]] = {
        "base": [f.base for f in frames],
        "register_only": [placement.compose(f.base, f.register_delta, None) for f in frames],
        "film_final": placements_for_film(frames),
    }
    out[config.PLACEMENT_NO_PINS] = solved_placements(conn, frames, "no_pins")
    out[config.PLACEMENT_ALL_PINS] = solved_placements(conn, frames, "all_pins")
    return out


def ffmpeg_writer(path, width: int, height: int) -> subprocess.Popen:
    binary = shutil.which("ffmpeg")
    if binary is None:
        import imageio_ffmpeg

        binary = imageio_ffmpeg.get_ffmpeg_exe()
    return subprocess.Popen(
        [
            binary,
            "-y",
            "-loglevel",
            "error",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "gray",
            "-s",
            f"{width}x{height}",
            "-r",
            str(config.RENDER_FPS),
            "-i",
            "-",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            str(path),
        ],
        stdin=subprocess.PIPE,
    )


def add_label(pane_u8: np.ndarray, lines: list[str]) -> None:
    for k, text in enumerate(lines):
        cv2.putText(
            pane_u8, text, (8, 20 + 18 * k), cv2.FONT_HERSHEY_SIMPLEX, 0.45, 255, 1, cv2.LINE_AA
        )


def to_u8(pane: np.ndarray) -> np.ndarray:
    return (np.clip(pane, 0.0, 1.0) * 255.0).astype(np.uint8)


def run(limit: int | None = None, force: bool = False) -> None:
    config.VIDEO_DIR.mkdir(parents=True, exist_ok=True)
    conn = tdb.connect()
    frames = fr.load_frames(limit=limit)
    finished = conn.execute(
        "SELECT COUNT(*) FROM frame_scores WHERE placement = 'film_final'"
    ).fetchone()[0]
    if (
        not force
        and finished >= len(frames) - 1
        and all((config.VIDEO_DIR / name).exists() for name in VIDEOS)
    ):
        print("[render] already done; delete video/ or use force=True to redo", flush=True)
        return
    pipeline = fr.connect_pipeline_readonly()
    norm = {
        r["product_id"]: (r["p01"], r["p99"])
        for r in pipeline.execute("SELECT product_id, p01, p99 FROM histogram_norm")
    }
    pipeline.close()
    placements = placements_for(conn, frames)
    queue_top = {
        r["idx"]
        for r in conn.execute(
            "SELECT idx FROM review_queue WHERE variant = 'all_pins' AND rank < ?",
            (max(1, len(frames) // 20),),
        )
    }
    pane = config.RENDER_PANE_PX
    writers = {name: ffmpeg_writer(config.VIDEO_DIR / name, pane * 2, pane) for name in VIDEOS}
    previous: dict[str, np.ndarray] = {}
    conn.execute("DELETE FROM frame_scores")
    t0 = time.perf_counter()
    for f in frames:
        image = fr.load_image(f.product_id)
        p01, p99 = norm.get(f.product_id, (None, None))
        if p01 is None:
            valid = fr.valid_mask(image)
            p01, p99 = np.percentile(image[valid], (1, 99)) if valid.any() else (0.0, 1.0)
        values = display_values(image, p01, p99)
        panes = {}
        for name, per_frame in placements.items():
            panes[name] = place(values, per_frame[f.index], pane)
            if name in previous:
                ncc, edge, overlap = score_pair(previous[name], panes[name])
                conn.execute(
                    "INSERT INTO frame_scores VALUES (?,?,?,?,?)",
                    (f.index, name, ncc, edge, overlap),
                )
        previous = panes
        for video, (left, right) in VIDEOS.items():
            a, b = to_u8(panes[left]), to_u8(panes[right])
            header = f"{f.index} {f.product_id[:8]} {f.image_time[:16]}"
            flags = ("PIN " if f.pin is not None else "") + (
                "REVIEW-QUEUE" if f.index in queue_top else ""
            )
            add_label(a, [LABELS[left], header])
            add_label(b, [LABELS[right], flags])
            writers[video].stdin.write(np.hstack([a, b]).tobytes())
        if f.index % 500 == 0:
            conn.commit()
            print(f"[render] {f.index}/{len(frames)} {time.perf_counter() - t0:.0f}s", flush=True)
    conn.commit()
    for name, w in writers.items():
        w.stdin.close()
        if w.wait() != 0:
            raise SystemExit(f"ffmpeg failed on {name}")
    print(f"[render] done in {time.perf_counter() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    run()
