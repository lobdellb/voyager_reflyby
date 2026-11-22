"""Overlay stills of flagged frames, and a page for browsing and labelling them.

Each frame gets four images on one shared canvas and crop: the three-colour overlay (previous
frame red, this frame light blue, next frame green) and each frame alone, for blinking between
them. Random unflagged control frames are mixed in, because a list made only of flagged frames can
show that flags can be right but not what they miss.
"""

from __future__ import annotations

import argparse
import html
import json
from pathlib import Path

import cv2
import numpy as np
import pandas as pd

from frame_checks import config, rendering, solving
from orb_trial import frames as fr
from orb_trial import step6_render as trial_render
from orb_trial import trial_db
from voyager_flyby import placement

PAD = 60
RENDER_PX = 1400  # rendered larger than shown, so that cropping keeps detail


def choose_lists(table: pd.DataFrame, seed: int = 39) -> dict[str, list[int]]:
    """Which frames to show, by the question each list asks. Pinned frames get their own list."""
    free = table[~table.pinned]
    top = config.TOP_PER_INDICATOR

    def worst(rows: pd.DataFrame, column: str) -> list[int]:
        return rows.sort_values(column, ascending=False).head(top).index.tolist()

    contradicted = free[free.f1_contradicted].assign(gap=lambda t: t.peak - t.n_at)
    unsupported = free[free.f1_unsupported].assign(gap=lambda t: -t.n_at - t.neighbours_at / 100)
    inconsistent = free[free.f2_inconsistent].assign(
        gap=lambda t: t[["bad_link_fraction", "bad_loop_fraction"]].max(axis=1)
    )
    rng = np.random.default_rng(seed)
    clean = free[free.n_flags == 0].index.to_numpy()
    pins = table[table.pinned]
    return {
        "Combined: most flags": free.sort_values("miss_score", ascending=False)
        .head(config.COMBINED_TOP)
        .index.tolist(),
        "1a. Images point elsewhere": worst(contradicted, "gap"),
        "1b. No image evidence": worst(unsupported, "gap"),
        "2. Links or loops disagree": worst(inconsistent, "gap"),
        "3. Unstable": worst(free, "bootstrap_rms_px"),
        "4. Largest error bar": worst(free, "position_sd_px"),
        "5. Rotation off": worst(free.assign(gap=free.rotation_error_deg.abs()), "gap"),
        "Control: no flags": sorted(
            int(i) for i in rng.choice(clean, min(config.CONTROL_FRAMES, len(clean)), replace=False)
        ),
        "Your stretch 4710-5060, every 10th": [i for i in range(4710, 5060, 10) if i in free.index],
        "Pins the images disagree with": worst(
            pins[pins.f1_contradicted].assign(gap=lambda t: t.peak - t.n_at), "gap"
        ),
    }


def crop_box(panes: list[np.ndarray], size: int) -> tuple[int, int, int, int]:
    """A square around the bright content of all the panes, so a small Saturn stays visible."""
    mask = np.zeros((size, size), dtype=bool)
    for p in panes:
        mask |= p > 0.25
    if not mask.any():
        return 0, size, 0, size
    rows, cols = np.flatnonzero(mask.any(axis=1)), np.flatnonzero(mask.any(axis=0))
    half = max(rows[-1] - rows[0], cols[-1] - cols[0]) // 2 + PAD
    half = min(half, size // 2)
    cr, cc = (rows[0] + rows[-1]) // 2, (cols[0] + cols[-1]) // 2
    r0 = int(np.clip(cr - half, 0, size - 2 * half))
    c0 = int(np.clip(cc - half, 0, size - 2 * half))
    return r0, r0 + 2 * half, c0, c0 + 2 * half


def caption(f: fr.Frame, row, previous: int | None, following: int | None, frames) -> dict:
    def neighbour(k):
        if k is None:
            return "none (dwell cut or film edge)"
        g = frames[k]
        pin = ", pinned" if g.pin is not None else ""
        return f"{k} {g.filter_name} {g.image_time[:16]}{pin}"

    return {
        "frame": f.index,
        "product": f.product_id[:8],
        "time": f.image_time[:16],
        "camera": f.camera,
        "filter": f.filter_name,
        "pinned": bool(row.pinned),
        "previous": neighbour(previous),
        "next": neighbour(following),
        "good links": int(row.good_links),
        "matches at position": int(row.n_at),
        "strongest other position": f"{int(row.peak)} matches, {row.peak_offset_px:.0f} px away",
        "bad links": f"{row.bad_link_fraction:.0%} of {int(row.n_links)}",
        "bad loops": f"{row.bad_loop_fraction:.0%} of {int(row.n_loops)}",
        "moves when links dropped": f"{row.bootstrap_rms_px:.1f} px",
        "error bar": f"{row.position_sd_px:.1f} px",
        "rotation off": f"{row.rotation_error_deg:+.2f} deg"
        + ("" if row.rotation_measured else " (unmeasured)"),
        "flags": ", ".join(
            name
            for name, on in (
                ("images point elsewhere", row.f1_contradicted),
                ("no image evidence", row.f1_unsupported),
                ("inconsistent", row.f2_inconsistent),
                ("unstable", row.f3_unstable),
                ("uncertain", row.f4_uncertain),
                ("rotation", row.f5_rotation),
            )
            if on
        )
        or "none",
    }


def render_frame(
    index: int,
    frames: list[fr.Frame],
    placements: list[placement.Transform],
    norm: dict,
    cut_at: int,
    cache: dict,
) -> tuple[int | None, int | None]:
    """Write the frame's four images. Neighbours are the film's, except across the dwell cut."""
    previous = index - 1 if index > 0 and index != cut_at else None
    following = index + 1 if index + 1 < len(frames) and index + 1 != cut_at else None
    size = RENDER_PX

    def pane(k: int | None) -> np.ndarray | None:
        if k is None:
            return None
        if k not in cache:
            if len(cache) > 12:
                cache.clear()
            f = frames[k]
            p01, p99 = norm[f.product_id]
            values = rendering.film_values(
                fr.load_image(f.product_id), p01, p99, config.OVERLAY_GAMMA
            )
            cache[k] = trial_render.place(values, placements[k], size)
        return cache[k]

    a, b, c = pane(previous), pane(index), pane(following)
    r0, r1, c0, c1 = crop_box([p for p in (a, b, c) if p is not None], size)
    show = config.STILL_PX

    def cut(p: np.ndarray | None) -> np.ndarray | None:
        if p is None:
            return None
        return cv2.resize(p[r0:r1, c0:c1], (show, show), interpolation=cv2.INTER_AREA)

    a, b, c = cut(a), cut(b), cut(c)
    out = config.GALLERY_DIR / "images"
    opts = [cv2.IMWRITE_JPEG_QUALITY, 88]
    cv2.imwrite(str(out / f"{index:05d}_overlay.jpg"), rendering.overlay(a, b, c), opts)
    blank = np.zeros((show, show), dtype=np.float32)
    for name, p in (("previous", a), ("this", b), ("next", c)):
        cv2.imwrite(
            str(out / f"{index:05d}_{name}.jpg"),
            (np.clip(p if p is not None else blank, 0, 1) * 255).astype(np.uint8),
            opts,
        )
    return previous, following


PAGE_TEMPLATE = Path(__file__).with_name("gallery_page.html")


def run(min_inliers: int = 8, only_frames: list[int] | None = None) -> None:
    (config.GALLERY_DIR / "images").mkdir(parents=True, exist_ok=True)
    frames = fr.load_frames()
    table = pd.read_pickle(config.ROOT / f"indicators_min{min_inliers}.pkl")
    lists = choose_lists(table)
    if only_frames is not None:
        lists = {"Pilot": only_frames}
    lists = {k: v for k, v in lists.items() if v}
    wanted = sorted({i for v in lists.values() for i in v})
    solved = solving.solve_all_pins(frames, min_inliers, trial_db.connect())
    placements = solving.placements_from_y(frames, solved.y)
    norm = rendering.load_norm()
    cut_at = rendering.dwell_insert_position(frames)
    cache: dict = {}
    info = {}
    for k, index in enumerate(wanted):
        previous, following = render_frame(index, frames, placements, norm, cut_at, cache)
        info[index] = {
            key: html.escape(str(value))
            for key, value in caption(
                frames[index], table.loc[index], previous, following, frames
            ).items()
        }
        if k % 50 == 0:
            print(f"[gallery] {k}/{len(wanted)}", flush=True)
    page = PAGE_TEMPLATE.read_text().replace("__DATA__", json.dumps({"lists": lists, "info": info}))
    (config.GALLERY_DIR / "index.html").write_text(page)
    print(f"[gallery] {len(wanted)} frames: {config.GALLERY_DIR / 'index.html'}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--min-inliers", type=int, default=8)
    run(parser.parse_args().min_inliers)
