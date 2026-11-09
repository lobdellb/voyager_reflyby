"""One side-by-side video of the ORB solve with pins: minimum inliers 8 on the left, 5 on the right.

Same placement rendering as the trial's videos, but with the film's brightness and the dwell
stills, which were the two notes on those videos. Burned into each frame: how far the two
settings place it apart, so a difference can be spotted without staring at both panes.
Also writes a CSV of every frame and a short list of the stretches that moved most.
"""

from __future__ import annotations

import argparse
import csv
import time

import numpy as np

from frame_checks import config, rendering, solving
from orb_trial import frames as fr
from orb_trial import step6_render as trial_render
from orb_trial import trial_db


def apart_px(a: list, b: list) -> np.ndarray:
    """Canvas px between two placements of each frame."""
    return np.array(
        [
            np.hypot(p.center_row - q.center_row, p.center_col - q.center_col) * p.zoom
            for p, q in zip(a, b, strict=True)
        ]
    )


def stretches(moved: np.ndarray, threshold: float, gap: int = 15) -> list[tuple[int, int]]:
    """Runs of frames at or over `threshold`, bridging gaps of up to `gap` frames."""
    idx = np.flatnonzero(moved >= threshold)
    if not len(idx):
        return []
    runs, start, last = [], int(idx[0]), int(idx[0])
    for i in idx[1:]:
        if i - last > gap:
            runs.append((start, last))
            start = int(i)
        last = int(i)
    runs.append((start, last))
    return runs


def video_seconds(index: int, dwell_at: int, held: int) -> float:
    """Where film frame `index` lands in this video, allowing for the dwell section."""
    return (index + (held if index >= dwell_at else 0)) / config.FPS


def run(start: int = 0, stop: int | None = None, name: str = "min_inliers_8_vs_5") -> None:
    """Solve the whole film, then render frames `start` to `stop`, the whole film by default."""
    config.VIDEO_DIR.mkdir(parents=True, exist_ok=True)
    frames = fr.load_frames()
    stop = len(frames) if stop is None else stop
    conn = trial_db.connect()
    low, high = config.INLIER_SETTINGS[1], config.INLIER_SETTINGS[0]
    solved_high = solving.solve_all_pins(frames, high, conn)
    solved_low = solving.solve_all_pins(frames, low, conn)
    left = solving.placements_from_y(frames, solved_high.y)
    right = solving.placements_from_y(frames, solved_low.y)
    moved = apart_px(left, right)
    good_high = solving.good_link_counts(len(frames), solved_high)
    good_low = solving.good_link_counts(len(frames), solved_low)

    pane = config.PANE_PX
    dwell_at = rendering.dwell_insert_position(frames)
    held_stills = rendering.dwell_panes(pane) if start <= dwell_at < stop else []
    held = sum(s[2] for s in held_stills)

    with open(config.VIDEO_DIR / f"{name}.csv", "w", newline="") as f:
        out = csv.writer(f)
        out.writerow(
            ["frame", "video_s", "apart_px", f"good_links_{high}", f"good_links_{low}", "pin"]
        )
        for fi in frames:
            out.writerow(
                [
                    fi.index,
                    round(video_seconds(fi.index, dwell_at, held), 2),
                    round(float(moved[fi.index]), 2),
                    int(good_high[fi.index]),
                    int(good_low[fi.index]),
                    int(fi.pin is not None),
                ]
            )

    lines = [
        f"frames placed at least {config.INLIER_MOVED_PX:g} px apart: "
        f"{int((moved >= config.INLIER_MOVED_PX).sum())} of {len(frames)}",
        f"at least 25 px: {int((moved >= 25).sum())}; at least 100 px: {int((moved >= 100).sum())}",
        f"unpinned frames with no good link: {high}: "
        f"{sum(good_high[f.index] == 0 and f.pin is None for f in frames)}, "
        f"{low}: {sum(good_low[f.index] == 0 and f.pin is None for f in frames)}",
        "",
        "stretches apart by at least 25 px (frames, video time, largest gap):",
    ]
    for a, b in stretches(moved, 25.0):
        t0, t1 = video_seconds(a, dwell_at, held), video_seconds(b, dwell_at, held)
        lines.append(
            f"  {a}-{b}  {int(t0 // 60)}:{t0 % 60:04.1f}-{int(t1 // 60)}:{t1 % 60:04.1f}"
            f"  {moved[a : b + 1].max():.0f} px"
        )
    (config.VIDEO_DIR / f"{name}.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines), flush=True)

    def labels(fi: fr.Frame) -> tuple[list[str], list[str]]:
        header = f"{fi.index} {fi.product_id[:8]} {fi.image_time[:16]}"
        flag = "PIN" if fi.pin is not None else ""
        apart = moved[fi.index]
        return (
            [f"min inliers {high}", header, f"good links {good_high[fi.index]} {flag}"],
            [
                f"min inliers {low}",
                f"apart {apart:.0f} px" + (" <<<" if apart >= config.INLIER_MOVED_PX else ""),
                f"good links {good_low[fi.index]} {flag}",
            ],
        )

    write_video(
        frames[start:stop],
        left,
        right,
        labels,
        config.VIDEO_DIR / f"{name}.mp4",
        held_stills,
        dwell_at,
    )


def write_video(
    frames: list[fr.Frame],
    left: list,
    right: list,
    labels,
    path,
    held_stills: list,
    dwell_at: int,
    gamma: float = 1.0,
) -> None:
    """Two placements of each frame side by side, with the dwell stills spliced in.

    `labels(frame)` gives the lines burned into the left and right panes.
    """
    pane = config.PANE_PX
    norm = rendering.load_norm()
    writer = trial_render.ffmpeg_writer(path, pane * 2, pane)
    t0 = time.perf_counter()

    def write_stills() -> None:
        for product_id, still, count in held_stills:
            a, b = still.copy(), still.copy()
            trial_render.add_label(a, [f"dwell still {product_id[:8]}", "not placed by the solve"])
            trial_render.add_label(b, [f"dwell still {product_id[:8]}", "not placed by the solve"])
            joined = np.hstack([a, b]).tobytes()
            for _ in range(count):
                writer.stdin.write(joined)

    for fi in frames:
        if fi.index == dwell_at:
            write_stills()
        image = fr.load_image(fi.product_id)
        p01, p99 = norm[fi.product_id]
        values = rendering.film_values(image, p01, p99, gamma)
        a = rendering.pane_u8(values, left[fi.index], pane)
        b = rendering.pane_u8(values, right[fi.index], pane)
        lines_a, lines_b = labels(fi)
        trial_render.add_label(a, lines_a)
        trial_render.add_label(b, lines_b)
        writer.stdin.write(np.hstack([a, b]).tobytes())
        if fi.index % 500 == 0:
            print(f"[video] {fi.index} {time.perf_counter() - t0:.0f}s", flush=True)
    writer.stdin.close()
    if writer.wait() != 0:
        raise SystemExit("ffmpeg failed")
    print(f"[video] {path.name} done in {time.perf_counter() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", type=int, default=0)
    parser.add_argument("--stop", type=int)
    parser.add_argument("--name", default="min_inliers_8_vs_5")
    args = parser.parse_args()
    run(args.start, args.stop, args.name)
