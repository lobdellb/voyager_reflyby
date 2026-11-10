"""One side-by-side video: the film as `register` placed it (left) against the film as the
pipeline now places it (right: rotation fix, ORB solve, pins), off to the side (turn 40).

Both are read from the pipeline database, so `register` and every ORB stage must be current.
Pins apply on both sides. Burned into each frame: how far apart the two place it and the
rotation difference, `register`'s agreement and status on the left, the ORB solve's good links
and review kind on the right. Also writes a CSV of every frame and a list of the stretches that
differ, with video times, to find the swaths where `register` looks better.

Two measures of difference. `apart` is how far apart the two place a frame; it is mostly slow
drift in where the whole film sits, which does not show as a jump. `local` is that difference
less its running median over LOCAL_WINDOW frames: a frame that one film moves against its
neighbours and the other does not, i.e. where one of them jumps. The flag and the listed
stretches use `local`.
"""

from __future__ import annotations

import argparse
import csv
import sqlite3

import numpy as np
from scipy.ndimage import median_filter

from frame_checks import config, rendering
from frame_checks.inlier_video import apart_px, stretches, video_seconds, write_video
from frame_checks.prep_video import fmt
from orb_trial import frames as fr
from voyager_flyby import placement

LOCAL_WINDOW = 31  # frames


def local_apart(left: list, right: list, window: int = LOCAL_WINDOW) -> np.ndarray:
    """Canvas px between the two placements, less the running median of that difference."""
    v = np.array(
        [
            ((q.center_row - p.center_row) * p.zoom, (q.center_col - p.center_col) * p.zoom)
            for p, q in zip(left, right, strict=True)
        ]
    )
    trend = median_filter(v, size=(window, 1), mode="nearest")
    return np.hypot(*(v - trend).T)


def load(conn: sqlite3.Connection, frames: list[fr.Frame], source: str) -> list:
    seq = placement.FrameSequence.load(conn, source=source)
    if [f.product_id for f in frames] != list(seq):
        raise SystemExit("the film's frame list changed under the trial's frame list")
    return [seq.transform(f.product_id, upto="override") for f in frames]


def run(start: int = 0, stop: int | None = None, name: str = "register_vs_orb") -> None:
    config.VIDEO_DIR.mkdir(parents=True, exist_ok=True)
    frames = fr.load_frames()
    n = len(frames)
    stop = n if stop is None else stop
    conn = fr.connect_pipeline_readonly()
    left, right = load(conn, frames, "register"), load(conn, frames, "film")
    moved = apart_px(left, right)
    local = local_apart(left, right)
    drot = np.array(
        [(b.rotation_deg or 0) - (a.rotation_deg or 0) for a, b in zip(left, right, strict=True)]
    )
    reg = {
        r["product_id"]: (r["agreement"], r["status"])
        for r in conn.execute("SELECT product_id, agreement, status FROM register")
    }
    orb = {
        r["product_id"]: (r["good_links"], r["review_kind"])
        for r in conn.execute("SELECT product_id, good_links, review_kind FROM orb_solve")
    }
    good = np.array([orb[f.product_id][0] for f in frames])
    agreement = np.array([reg.get(f.product_id, (np.nan, ""))[0] or np.nan for f in frames])
    unmatched = np.array([reg.get(f.product_id, (0, ""))[1] == "unmatched" for f in frames])

    dwell_at = rendering.dwell_insert_position(frames)
    stills = rendering.dwell_panes(config.PANE_PX)
    held = sum(s[2] for s in stills)
    held_stills = stills if start <= dwell_at < stop else []

    with open(config.VIDEO_DIR / f"{name}.csv", "w", newline="") as f:
        out = csv.writer(f)
        out.writerow(
            [
                "frame",
                "video_s",
                "product_id",
                "apart_px",
                "local_px",
                "rotation_diff_deg",
                "register_agreement",
                "register_status",
                "orb_good_links",
                "orb_review",
                "pin",
            ]
        )
        for fi in frames:
            k = fi.index
            out.writerow(
                [
                    k,
                    round(video_seconds(k, dwell_at, held), 2),
                    fi.product_id,
                    round(float(moved[k]), 2),
                    round(float(local[k]), 2),
                    round(float(drot[k]), 3),
                    reg.get(fi.product_id, (None, None))[0],
                    reg.get(fi.product_id, (None, None))[1],
                    int(good[k]),
                    orb[fi.product_id][1] or "",
                    int(fi.pin is not None),
                ]
            )

    lines = [
        f"frames placed at least 5 px apart: {int((moved >= 5).sum())} of {n}; "
        f"10+ px: {int((moved >= 10).sum())}; 25+ px: {int((moved >= 25).sum())}; "
        f"100+ px: {int((moved >= 100).sum())} (mostly slow drift in where the film sits)",
        f"frames where one film jumps against its neighbours and the other does not (local, "
        f"{LOCAL_WINDOW}-frame running median removed): 10+ px: {int((local >= 10).sum())}; "
        f"25+ px: {int((local >= 25).sum())}; 100+ px: {int((local >= 100).sum())}",
        f"frames with the rotation changed by the fix (beyond 0.1 deg): "
        f"{int((np.abs(drot) > 0.1).sum())}",
    ]
    for px in config.PREP_REPORT_PX:
        lines += [
            "",
            f"stretches where local is at least {px:g} px (frames, video time, largest local; "
            "register: median agreement, unmatched frames; ORB: median good links):",
        ]
        for a, b in stretches(local, px):
            t0, t1 = video_seconds(a, dwell_at, held), video_seconds(b, dwell_at, held)
            s = slice(a, b + 1)
            lines.append(
                f"  {a}-{b}  {fmt(t0)}-{fmt(t1)}  {local[s].max():.0f} px  "
                f"register {np.nanmedian(agreement[s]):.2f}, {int(unmatched[s].sum())} unmatched; "
                f"ORB links {np.median(good[s]):.0f}"
            )
    (config.VIDEO_DIR / f"{name}.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines), flush=True)

    def labels(fi: fr.Frame) -> tuple[list[str], list[str]]:
        k = fi.index
        flag = "PIN" if fi.pin is not None else ""
        ag, status = reg.get(fi.product_id, (None, ""))
        links, kind = orb[fi.product_id]
        return (
            [
                "register (the film before turn 40)",
                f"{k} {fi.product_id[:8]} {fi.image_time[:16]}",
                f"agreement {ag:.2f} {status} {flag}" if ag is not None else f"{status} {flag}",
            ],
            [
                "rotation fix + ORB solve (the film now)",
                f"apart {moved[k]:.0f} px, local {local[k]:.0f} px, rotation {drot[k]:+.1f} deg"
                + (" <<<" if local[k] >= config.PREP_REPORT_PX[-1] else ""),
                f"good links {links} {flag}" + (f" [{kind}]" if kind else ""),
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
    parser.add_argument("--name", default="register_vs_orb")
    args = parser.parse_args()
    run(args.start, args.stop, args.name)
