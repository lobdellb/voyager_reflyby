"""Ways to look at the rotation result, written to `rotation/` with an index page.

- A plot of the measured error along the film, with your hand-set pin rotations for comparison.
- An independent check: the long axis of Saturn and its rings, measured from each frame's pixels
  without any matching. Correct rotations should hold it steady.
- A stacked image per episode, before and after. Stacking blurs anything that does not line up.
- A slowed side-by-side video of each episode, with a fixed guide line for judging tilt.
"""

from __future__ import annotations

import html
import json
from pathlib import Path

import cv2
import numpy as np
import pandas as pd
import plotly.graph_objects as go

from frame_checks import config, dense_matches, rendering, rotation, solving
from orb_trial import frames as fr
from orb_trial import step6_render as trial_render
from orb_trial import trial_db
from voyager_flyby import placement

PAGE_TEMPLATE = Path(__file__).with_name("rotation_page.html")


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
    """Whether scene content runs off the canvas or the source frame, which skews the moments."""
    bright = pane > 0.25 * max(float(pane.max()), 1e-6)
    border = np.zeros_like(bright)
    border[:3, :] = border[-3:, :] = border[:, :3] = border[:, -3:] = True
    return bool((bright & border).any())


def circular_median_axis(angles: np.ndarray) -> float:
    """The median of angles that wrap at 180 degrees."""
    a = np.median(np.exp(2j * np.radians(angles)).real)
    b = np.median(np.exp(2j * np.radians(angles)).imag)
    return float(0.5 * np.degrees(np.arctan2(b, a)))


def wrap_axis(angle: np.ndarray) -> np.ndarray:
    return (angle + 90.0) % 180.0 - 90.0


def axis_table(frames, before, after, norm, first: int, last: int) -> pd.DataFrame:
    rows = []
    for k in range(first, last + 1):
        f = frames[k]
        p01, p99 = norm[f.product_id]
        values = rendering.film_values(fr.load_image(f.product_id), p01, p99)
        a = np.maximum(trial_render.place(values, before[k], 500), 0)
        b = np.maximum(trial_render.place(values, after[k], 500), 0)
        ang_a, el_a = long_axis_deg(a)
        ang_b, el_b = long_axis_deg(b)
        ok = el_a >= config.RING_AXIS_MIN_ELONGATION and not touches_edge(a)
        rows.append({"idx": k, "filter": f.filter_name, "before": ang_a, "after": ang_b, "ok": ok})
    return pd.DataFrame(rows).set_index("idx")


def stack(frames, placements, norm, first: int, last: int, size: int = 900) -> np.ndarray:
    """The mean of an episode's frames, each at its placement."""
    total, count = (
        np.zeros((size, size), dtype=np.float32),
        np.zeros((size, size), dtype=np.float32),
    )
    for k in range(first, last + 1):
        f = frames[k]
        p01, p99 = norm[f.product_id]
        values = rendering.film_values(fr.load_image(f.product_id), p01, p99, config.OVERLAY_GAMMA)
        pane = trial_render.place(values, placements[k], size)
        good = pane >= 0
        total[good] += pane[good]
        count[good] += 1.0
    return total / np.maximum(count, 1.0)


def central_crop(a: np.ndarray, b: np.ndarray, margin: int = 40) -> tuple[np.ndarray, np.ndarray]:
    """The same crop of two stacks, around the bright content of the first."""
    mask = a > 0.25
    if not mask.any():
        return a, b
    rows, cols = np.flatnonzero(mask.any(axis=1)), np.flatnonzero(mask.any(axis=0))
    half = max(rows[-1] - rows[0], cols[-1] - cols[0]) // 2 + margin
    cr, cc = (rows[0] + rows[-1]) // 2, (cols[0] + cols[-1]) // 2
    h = a.shape[0]
    half = min(half, h // 2)
    r0, c0 = int(np.clip(cr - half, 0, h - 2 * half)), int(np.clip(cc - half, 0, h - 2 * half))
    return a[r0 : r0 + 2 * half, c0 : c0 + 2 * half], b[r0 : r0 + 2 * half, c0 : c0 + 2 * half]


def draw_guide(pane: np.ndarray, angle: float) -> None:
    """A thin fixed line through the centre at the steady long-axis angle."""
    h = pane.shape[0]
    th = np.radians(angle)
    dx, dy = np.cos(th) * h, np.sin(th) * h
    c = h // 2
    cv2.line(pane, (int(c - dx), int(c - dy)), (int(c + dx), int(c + dy)), 150, 1, cv2.LINE_AA)


def episode_video(frames, before, after, norm, first, last, guide, name) -> None:
    pane = config.PANE_PX
    a0 = max(0, first - config.EPISODE_CONTEXT_FRAMES)
    b0 = min(len(frames) - 1, last + config.EPISODE_CONTEXT_FRAMES)
    saved = trial_render.config.RENDER_FPS
    trial_render.config.RENDER_FPS = config.EPISODE_VIDEO_FPS
    writer = trial_render.ffmpeg_writer(config.ROTATION_DIR / name, pane * 2, pane)
    trial_render.config.RENDER_FPS = saved
    for k in range(a0, b0 + 1):
        f = frames[k]
        p01, p99 = norm[f.product_id]
        values = rendering.film_values(fr.load_image(f.product_id), p01, p99, config.OVERLAY_GAMMA)
        a = rendering.pane_u8(values, before[k], pane)
        b = rendering.pane_u8(values, after[k], pane)
        for p in (a, b):
            draw_guide(p, guide)
        inside = first <= k <= last
        trial_render.add_label(a, ["schedule rotation", f"{k} {f.filter_name} {f.image_time[:16]}"])
        trial_render.add_label(
            b,
            [
                "corrected rotation",
                f"added {after[k].rotation_deg - before[k].rotation_deg:+.2f} deg"
                + ("" if inside else " (outside episode)"),
            ],
        )
        writer.stdin.write(np.hstack([a, b]).tobytes())
    writer.stdin.close()
    if writer.wait() != 0:
        raise SystemExit("ffmpeg failed")


def plot(solution: pd.DataFrame, episodes: pd.DataFrame, axis: pd.DataFrame | None) -> str:
    fig = go.Figure()
    measured = solution[solution.supported == 1]
    fig.add_scatter(
        x=measured.index,
        y=measured.raw_delta_deg,
        mode="markers",
        name="Measured from matches",
        marker={"size": 4, "color": "#4c78a8"},
    )
    applied = solution[solution.in_episode == 1]
    fig.add_scatter(
        x=applied.index,
        y=applied.applied_delta_deg,
        mode="markers",
        name="Applied, smoothed per filter",
        marker={"size": 5, "color": "#f58518"},
    )
    hand = solution[solution.pin_delta_deg.abs() > 0.01]
    fig.add_scatter(
        x=hand.index,
        y=hand.pin_delta_deg,
        mode="markers",
        name="Your pins",
        marker={"size": 12, "color": "#e45756", "symbol": "x"},
    )
    if axis is not None and len(axis):
        fig.add_scatter(
            x=axis.index,
            y=axis.axis_estimate,
            mode="markers",
            name="Independent: ring long axis",
            marker={"size": 4, "color": "#54a24b"},
        )
    for e in episodes.itertuples():
        fig.add_vrect(x0=e.first_idx, x1=e.last_idx, fillcolor="#888", opacity=0.15, line_width=0)
    fig.update_layout(
        xaxis_title="Film frame",
        yaxis_title="Rotation to add to the schedule (deg)",
        yaxis={"range": [-6, 6]},
        template="plotly_dark",
        margin={"t": 30},
        height=480,
        legend={"orientation": "h", "y": 1.08},
    )
    return fig.to_html(full_html=False, include_plotlyjs="cdn")


def run() -> None:
    config.ROTATION_DIR.mkdir(parents=True, exist_ok=True)
    conn = dense_matches.connect()
    trial_conn = trial_db.connect()
    frames = fr.load_frames()
    n = len(frames)
    solution = pd.read_sql("SELECT * FROM rotation_solution", conn).set_index("idx")
    episodes = pd.read_sql("SELECT * FROM rotation_episodes", conn)
    before: list[placement.Transform] = solving.placements_from_y(
        frames, solving.solve_all_pins(frames, 8, trial_conn).y
    )
    after = rotation.placements_after(frames, conn, trial_conn)
    norm = rendering.load_norm()
    revotes = pd.read_sql("SELECT * FROM revotes", conn)

    sections, axes, checks = [], [], []
    for e in episodes.itertuples():
        first, last = e.first_idx, e.last_idx
        a0, b0 = (
            max(0, first - config.EPISODE_CONTEXT_FRAMES),
            min(n - 1, last + config.EPISODE_CONTEXT_FRAMES),
        )
        axis = axis_table(frames, before, after, norm, a0, b0)
        good = axis[axis.ok]
        outside = good[(good.index < first) | (good.index > last)]
        inside = good[(good.index >= first) & (good.index <= last)]
        guide = circular_median_axis(good.after.to_numpy()) if len(good) else 0.0
        spread = {}
        if len(inside):
            spread = {
                "before": float(wrap_axis(inside.before - guide).std()),
                "after": float(wrap_axis(inside.after - guide).std()),
            }
            ax = inside.copy()
            # the axis angle grows with rotation in the render's (x, y) convention
            ax["axis_estimate"] = (
                wrap_axis(circular_median_axis(outside.before.to_numpy()) - ax.before)
                if len(outside)
                else np.nan
            )
            axes.append(ax)
        name = f"episode_{first}_{last}"
        stacks = stack(frames, before, norm, first, last), stack(frames, after, norm, first, last)
        left, right = central_crop(*stacks)
        joined = np.hstack([left, np.ones((left.shape[0], 6)), right])
        cv2.imwrite(
            str(config.ROTATION_DIR / f"{name}_stack.png"),
            (np.clip(joined, 0, 1) * 255).astype(np.uint8),
        )
        episode_video(frames, before, after, norm, first, last, guide, f"{name}.mp4")
        sections.append(
            f"<h2>Frames {first}-{last}</h2><p>{e.n_frames} frames, {html.escape(e.first_time)} to "
            f"{html.escape(e.last_time)}, largest correction {e.peak_delta_deg:+.1f}&deg;. "
            + (
                f"Ring long-axis scatter inside the episode: {spread['before']:.2f}&deg; before, "
                f"{spread['after']:.2f}&deg; after ({len(inside)} frames usable)."
                if spread
                else "Too few frames to measure the ring long axis."
            )
            + f"</p><p>Stack of all frames, schedule on the left and corrected on the right. "
            f"Sharper is better.</p><img src='{name}_stack.png' alt='stacked frames'>"
            f"<p>Side by side at {config.EPISODE_VIDEO_FPS} fps, with "
            f"{config.EPISODE_CONTEXT_FRAMES} frames of context each side:</p>"
            f"<video controls loop src='{name}.mp4'></video>"
        )
        print(f"[rotation-review] {name}: {spread}", flush=True)
        checks.append({"first": first, "last": last, "usable_frames": len(inside), **spread})

    axis_all = pd.concat(axes) if axes else None
    hand = solution[solution.pin_delta_deg.abs() > 0.01]
    rows = "".join(
        f"<tr><td>{i}</td><td>{frames[i].filter_name}</td><td>{r.pin_delta_deg:+.1f}</td>"
        f"<td>{r.raw_delta_deg:+.2f}</td><td>{r.applied_delta_deg:+.2f}</td><td>{int(r.n_measurements)}</td></tr>"
        for i, r in hand.iterrows()
    )
    usable_before = int((revotes.inliers_before >= 8).sum())
    usable_after = int((revotes.inliers_after >= 8).sum())
    page = PAGE_TEMPLATE.read_text().format(
        plot=plot(solution, episodes, axis_all),
        rows=rows,
        usable_before=usable_before,
        usable_after=usable_after,
        sections="".join(sections),
    )
    (config.ROTATION_DIR / "index.html").write_text(page)
    (config.ROTATION_DIR / "axis_check.json").write_text(json.dumps(checks, indent=1))
    print(f"[rotation-review] {config.ROTATION_DIR / 'index.html'}", flush=True)


if __name__ == "__main__":
    run()
