"""Take one link apart: draw its matches and show the frames overlaid.

    uv run python -m orb_trial.inspect_pair 1041 1042

Green lines are inliers, red are matches outside the winning group. The lower row
overlays the two frames (first red, second cyan) under each placement: anything that
lines up looks grey or white, and any misalignment shows as colour fringes.
"""

from __future__ import annotations

import argparse

import cv2
import numpy as np

from orb_trial import config
from orb_trial import frames as fr
from orb_trial import step2_blemishes as blem
from orb_trial import step3_links as links
from orb_trial import step6_render as render
from orb_trial import trial_db as tdb

MAX_LINES = 150
PANEL = 640


def overlay(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """First frame in red, second in cyan (BGR order)."""
    return np.dstack([render.to_u8(b), render.to_u8(b), render.to_u8(a)])


def match_panel(fi, fj, ki, kj, detail, row) -> np.ndarray:
    def small(frame):
        view = fr.build_view(fr.load_image(frame.product_id), frame.base)
        return view, cv2.resize(view.image, (PANEL, PANEL), interpolation=cv2.INTER_AREA)

    view_i, small_i = small(fi)
    view_j, small_j = small(fj)
    picture = cv2.cvtColor(np.hstack([small_i, small_j]), cv2.COLOR_GRAY2BGR)

    def to_panel(v_rc, view, x_offset):
        sx = PANEL / view.image.shape[1]
        sy = PANEL / view.image.shape[0]
        return (
            int((v_rc[1] - view.origin_col) * sx) + x_offset,
            int((v_rc[0] - view.origin_row) * sy),
        )

    matches, mask = detail["matches"], detail["inlier_mask"]
    order = sorted(range(len(matches)), key=lambda k: not mask[k])[:MAX_LINES]
    for k in order:
        ia, ib, _ = matches[k]
        color = (0, 220, 0) if mask[k] else (0, 0, 220)
        cv2.line(
            picture,
            to_panel(ki["v_rc"][ia], view_i, 0),
            to_panel(kj["v_rc"][ib], view_j, PANEL),
            color,
            1,
            cv2.LINE_AA,
        )
    text = (
        f"{fi.index}->{fj.index} {fi.camera}/{fj.camera} {fi.filter_name}/{fj.filter_name} "
        f"matches {row['n_matches']} inliers {row['n_inliers']} runner-up {row['n_runner_up']} "
        f"d=({row['d_row'] or 0:.1f},{row['d_col'] or 0:.1f}) "
        f"source shift {row['source_shift_px'] or 0:.1f}"
    )
    cv2.putText(picture, text, (6, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 255), 1)
    return picture


def overlay_panel(
    conn, frames, fi, fj, names=("film_final", config.PLACEMENT_ALL_PINS), placements=None
) -> np.ndarray:
    all_placements = placements or render.placements_for(conn, frames)
    panes = []
    values = {}
    for f in (fi, fj):
        image = fr.load_image(f.product_id)
        valid = fr.valid_mask(image)
        lo, hi = np.percentile(image[valid], (1, 99.5)) if valid.any() else (0.0, 1.0)
        values[f.index] = render.display_values(image, lo, hi)
    for name in names:
        a = render.place(values[fi.index], all_placements[name][fi.index], PANEL)
        b = render.place(values[fj.index], all_placements[name][fj.index], PANEL)
        picture = overlay(a, b).copy()
        cv2.putText(picture, name, (6, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
        panes.append(picture)
    return np.hstack(panes)


def draw(
    i: int, j: int, conn=None, frames=None, with_overlay: bool = True, placements=None
) -> np.ndarray:
    conn = conn or tdb.connect()
    frames = frames or fr.load_frames()
    fi, fj = frames[i], frames[j]
    flagged = {c: blem.load_flagged(c) for c in {fi.camera, fj.camera}}
    ki = links.load_clean_features(fi, flagged)
    kj = links.load_clean_features(fj, flagged)
    row, detail = links.measure_link(fi, fj, ki, kj)
    top = match_panel(fi, fj, ki, kj, detail, row)
    if not with_overlay:
        return top
    return np.vstack([top, overlay_panel(conn, frames, fi, fj, placements=placements)])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("i", type=int)
    parser.add_argument("j", type=int)
    args = parser.parse_args()
    config.INSPECT_DIR.mkdir(parents=True, exist_ok=True)
    path = config.INSPECT_DIR / f"pair_{args.i}_{args.j}.png"
    cv2.imwrite(str(path), draw(args.i, args.j))
    print(path)


if __name__ == "__main__":
    main()
