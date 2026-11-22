"""One side-by-side video: the ORB solve with pins as it was (left) against the same solve with
keypoints found on the denoised preparation (right, `ORB_TRIAL_PREP=denoise`).

Both solves are read from their trial databases, so both trials must have run. Burned into each
frame: good links on each side and how far apart the two place it. Also writes a CSV of every
frame and a list of the stretches that differ, with video times, so only those need watching.
"""

from __future__ import annotations

import argparse
import csv
import sqlite3

import numpy as np

from frame_checks import config, rendering
from frame_checks.inlier_video import apart_px, stretches, video_seconds, write_video
from orb_trial import frames as fr
from orb_trial import step6_render as trial_render

REGIONS = [(0, 4710), (4710, 5060), (5060, 5250), (5250, 5726), (5726, 6000), (6000, 10**6)]


def connect(prep: str) -> sqlite3.Connection:
    path = config.PREP_ROOTS[prep] / "orb_trial.sqlite"
    if not path.exists():
        raise SystemExit(f"{path} is missing: run the trial with ORB_TRIAL_PREP={prep} first")
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def good_links(conn: sqlite3.Connection, n: int) -> np.ndarray:
    out = np.zeros(n, dtype=int)
    for r in conn.execute("SELECT idx, n_good_links FROM solutions WHERE variant = 'all_pins'"):
        out[r["idx"]] = r["n_good_links"] or 0
    return out


def fmt(seconds: float) -> str:
    return f"{int(seconds // 60)}:{seconds % 60:04.1f}"


def region_table(frames: list[fr.Frame], good_a: np.ndarray, good_b: np.ndarray, moved) -> list:
    lines = [
        "unpinned frames with no good link, by stretch (before -> denoised); frames apart 25+ px:"
    ]
    free = np.array([f.pin is None for f in frames])
    for a, b in REGIONS:
        b = min(b, len(frames))
        s = slice(a, b)
        n = int(free[s].sum())
        zero_a = int(((good_a[s] == 0) & free[s]).sum())
        zero_b = int(((good_b[s] == 0) & free[s]).sum())
        lines.append(
            f"  {a}-{b}: {zero_a} -> {zero_b} of {n} unpinned; apart 25+ px: "
            f"{int((moved[s] >= 25).sum())}"
        )
    return lines


def run(start: int = 0, stop: int | None = None, name: str = "orb_plain_vs_denoise") -> None:
    config.VIDEO_DIR.mkdir(parents=True, exist_ok=True)
    frames = fr.load_frames()
    n = len(frames)
    stop = n if stop is None else stop
    plain, denoise = connect("plain"), connect("denoise")
    left = trial_render.solved_placements(plain, frames, "all_pins")
    right = trial_render.solved_placements(denoise, frames, "all_pins")
    good_a, good_b = good_links(plain, n), good_links(denoise, n)
    moved = apart_px(left, right)

    dwell_at = rendering.dwell_insert_position(frames)
    stills = rendering.dwell_panes(config.PANE_PX)
    held = sum(s[2] for s in stills)  # video times count the dwell even when not rendering it
    held_stills = stills if start <= dwell_at < stop else []

    with open(config.VIDEO_DIR / f"{name}.csv", "w", newline="") as f:
        out = csv.writer(f)
        out.writerow(
            ["frame", "video_s", "apart_px", "good_links_before", "good_links_denoised", "pin"]
        )
        for fi in frames:
            out.writerow(
                [
                    fi.index,
                    round(video_seconds(fi.index, dwell_at, held), 2),
                    round(float(moved[fi.index]), 2),
                    int(good_a[fi.index]),
                    int(good_b[fi.index]),
                    int(fi.pin is not None),
                ]
            )

    free = np.array([f.pin is None for f in frames])
    lines = [
        f"frames placed at least 5 px apart: {int((moved >= 5).sum())} of {n}; "
        f"10+ px: {int((moved >= 10).sum())}; 25+ px: {int((moved >= 25).sum())}; "
        f"100+ px: {int((moved >= 100).sum())}",
        f"unpinned frames with no good link: before {int(((good_a == 0) & free).sum())}, "
        f"denoised {int(((good_b == 0) & free).sum())}",
        "",
        *region_table(frames, good_a, good_b, moved),
    ]
    for px in config.PREP_REPORT_PX:
        lines += [
            "",
            f"stretches apart by at least {px:g} px (frames, video time, largest gap, "
            "median good links before -> denoised):",
        ]
        for a, b in stretches(moved, px):
            t0, t1 = video_seconds(a, dwell_at, held), video_seconds(b, dwell_at, held)
            lines.append(
                f"  {a}-{b}  {fmt(t0)}-{fmt(t1)}  {moved[a : b + 1].max():.0f} px  "
                f"links {np.median(good_a[a : b + 1]):.0f} -> {np.median(good_b[a : b + 1]):.0f}"
            )
    (config.VIDEO_DIR / f"{name}.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines), flush=True)

    def labels(fi: fr.Frame) -> tuple[list[str], list[str]]:
        flag = "PIN" if fi.pin is not None else ""
        apart = moved[fi.index]
        return (
            [
                "ORB as before",
                f"{fi.index} {fi.product_id[:8]} {fi.image_time[:16]}",
                f"good links {good_a[fi.index]} {flag}",
            ],
            [
                "ORB, denoised before detection",
                f"apart {apart:.0f} px" + (" <<<" if apart >= config.INLIER_MOVED_PX else ""),
                f"good links {good_b[fi.index]} {flag}",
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
        gamma=config.PREP_VIDEO_GAMMA,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", type=int, default=0)
    parser.add_argument("--stop", type=int)
    parser.add_argument("--name", default="orb_plain_vs_denoise")
    args = parser.parse_args()
    run(args.start, args.stop, args.name)
