"""A parameter-space family of synthetic Saturn images (turn 27).

Detached from the real mission entirely: seven camera/sun pose parameters
(distance, inclination, azimuth, roll, pointing offset row/col, sun
elevation), each with its own hand-chosen sample values (`config.py`,
`SYNTH_SWEEP_*`), swept as a full Cartesian grid -- no database, no
`spice_geometry`, no pipeline stage. Reuses `synth_render.render_synthetic_pane`
exactly as turn 26 left it; the only new work is building the `row` dict
that function expects, from these seven human-readable parameters instead
of a real frame's SPICE geometry.

Every row uses the identity camera matrix. Saturn always sits on the
boresight at `(0, 0, distance_km)`; "camera inclination/azimuth" are
expressed entirely through how `saturn_pole_j2000`/`sun_from_saturn_km` are
built relative to that fixed axis (see `camera_pose`), not by rotating a
camera matrix. Pointing offset is purely a canvas re-centering choice
(`saturn_row`/`saturn_col`), exactly as `synth_render.camera_rays` already
treats it for the real mission -- the "true" Saturn always projects to
exactly the optical axis; only where the canvas is centred moves.
"""

from __future__ import annotations

import csv
import itertools
import json
import math
from pathlib import Path

import numpy as np
from PIL import ImageDraw

from voyager_flyby import config, spice_geom
from voyager_flyby.experiments import synth_render

# Fixed order; used consistently for the grid, filenames, captions, and the
# manifest's columns.
AXES = (
    ("distance_frac", config.SYNTH_SWEEP_DISTANCE_FRAC),
    ("inclination_deg", config.SYNTH_SWEEP_INCLINATION_DEG),
    ("azimuth_deg", config.SYNTH_SWEEP_AZIMUTH_DEG),
    ("roll_deg", config.SYNTH_SWEEP_ROLL_DEG),
    ("offset_row_frac", config.SYNTH_SWEEP_OFFSET_FRAC),
    ("offset_col_frac", config.SYNTH_SWEEP_OFFSET_FRAC),
    ("sun_elevation_deg", config.SYNTH_SWEEP_SUN_ELEVATION_DEG),
)

CAPTION_COLOR = (80, 160, 255)  # same blue notebook_helpers.RING_COLOURS uses


# --------------------------------------------------------------------------
# camera pose -- the one piece of new geometry (turns/27/plan.md SS1)
# --------------------------------------------------------------------------


def camera_pose(
    inclination_deg: float, azimuth_deg: float, roll_deg: float, sun_elevation_deg: float
) -> tuple[np.ndarray, np.ndarray]:
    """(pole_j2000, sun_from_saturn direction), both unit vectors.

    Built in Saturn's own body frame (pole along body-Z, the sun's
    azimuthal reference direction along body-X by choice -- that choice is
    what pins "azimuth=0 means camera aligned with the sun"), then rotated
    so the camera's own direction lands on (0, 0, -1) in the render frame
    (plan.md SS1's derivation: this reproduces `ring_opening_deg`'s and
    `solar_ring_opening_deg`'s exact formulas when inverted, confirmed by
    the tests in test_synth_sweep.py, not just by this derivation). Roll is
    applied last, as a rotation of the X/Y components only, about the
    boresight.
    """
    i = math.radians(inclination_deg)
    a = math.radians(azimuth_deg)
    e = math.radians(sun_elevation_deg)
    u = np.array([math.cos(i) * math.cos(a), math.cos(i) * math.sin(a), math.sin(i)])
    v = np.array([0.0, 0.0, -1.0])
    rot = spice_geom.rotation_between_vectors(u, v)

    pole = rot @ np.array([0.0, 0.0, 1.0])
    sun = rot @ np.array([math.cos(e), 0.0, math.sin(e)])

    theta = math.radians(roll_deg)
    c, s = math.cos(theta), math.sin(theta)

    def roll_xy(vec: np.ndarray) -> np.ndarray:
        x, y, z = vec
        return np.array([x * c - y * s, x * s + y * c, z])

    return roll_xy(pole), roll_xy(sun)


# --------------------------------------------------------------------------
# distance and pointing-offset placement
# --------------------------------------------------------------------------


def distance_km_for(distance_frac: float, pane_px: int) -> float:
    """Distance at which Saturn's equatorial diameter spans
    distance_frac * pane_px canvas pixels, at PLATE_SCALE_NA -- inverts
    spice_geom.angular_radius_px."""
    target_radius_px = distance_frac * pane_px / 2.0
    angle_deg = target_radius_px * config.PLATE_SCALE_NA
    return config.SATURN_EQ_RADIUS_KM / math.sin(math.radians(angle_deg))


def sliver_limit_px(distance_km: float) -> float:
    """Offset (px) at which only SYNTH_SWEEP_SLIVER_PX of Saturn remains on
    canvas -- using the ring system's own outer radius, not just the disk,
    since the rings reach further than the disk in every direction except
    exactly pole-on."""
    outer_km = max(outer for _inner, outer, _albedo in config.SYNTH_RING_BANDS)
    reach_px = spice_geom.angular_radius_px(outer_km, distance_km, config.PLATE_SCALE_NA)
    return config.SYNTH_PANE_PX / 2.0 + reach_px - config.SYNTH_SWEEP_SLIVER_PX


# --------------------------------------------------------------------------
# one synthetic row
# --------------------------------------------------------------------------


def synthetic_row(
    distance_frac: float,
    inclination_deg: float,
    azimuth_deg: float,
    roll_deg: float,
    offset_row_frac: float,
    offset_col_frac: float,
    sun_elevation_deg: float,
    pane_px: int,
) -> dict:
    distance_km = distance_km_for(distance_frac, pane_px)
    pole, sun = camera_pose(inclination_deg, azimuth_deg, roll_deg, sun_elevation_deg)
    limit = sliver_limit_px(distance_km)
    state = {
        "saturn_pos_km": [0.0, 0.0, distance_km],
        "saturn_pole_j2000": pole.tolist(),
        "sun_from_saturn_km": sun.tolist(),
        "saturn_vel_km_s": [0.0, 0.0, 0.0],
        "sun_from_sc_km": sun.tolist(),
    }
    return dict(
        saturn_row=config.SPICE_OPTICAL_AXIS_ROW + offset_row_frac * limit,
        saturn_col=config.SPICE_OPTICAL_AXIS_COL + offset_col_frac * limit,
        distance_km=distance_km,
        plate_scale_deg_px=config.PLATE_SCALE_NA,
        cmatrix_json=json.dumps([1, 0, 0, 0, 1, 0, 0, 0, 1]),
        state_json=json.dumps(state),
    )


# --------------------------------------------------------------------------
# grid, filenames, captions, manifest
# --------------------------------------------------------------------------


def grid() -> list[dict]:
    """Every combination, as a dict keyed by AXES' names."""
    names = [n for n, _ in AXES]
    combos = itertools.product(*(v for _, v in AXES))
    return [dict(zip(names, combo, strict=True)) for combo in combos]


def filename_for(params: dict) -> str:
    return (
        f"d{params['distance_frac']:.2f}"
        f"_i{params['inclination_deg']:+03.0f}"
        f"_az{params['azimuth_deg']:03.0f}"
        f"_r{params['roll_deg']:02.0f}"
        f"_or{round(params['offset_row_frac'] * 100):02d}"
        f"_oc{round(params['offset_col_frac'] * 100):02d}"
        f"_e{params['sun_elevation_deg']:02.0f}.png"
    )


def caption_lines(params: dict) -> list[str]:
    return [
        f"d={params['distance_frac']:.2f}x  i={params['inclination_deg']:+.0f}deg"
        f"  az={params['azimuth_deg']:.0f}deg  roll={params['roll_deg']:.0f}deg",
        f"offset=({params['offset_row_frac']:.0%},{params['offset_col_frac']:.0%})"
        f"  sun_elev={params['sun_elevation_deg']:.0f}deg",
    ]


# --------------------------------------------------------------------------
# orchestration
# --------------------------------------------------------------------------


def run(out_dir: Path, pane_px: int | None = None, combos: list[dict] | None = None) -> Path:
    """`combos` is exposed for a smoke-test slice; defaults to the full grid."""
    pane_px = pane_px if pane_px is not None else config.SYNTH_PANE_PX
    combos = combos if combos is not None else grid()

    images_dir = out_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)

    with open(out_dir / "manifest.csv", "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["filename", *[n for n, _ in AXES]])
        for n, params in enumerate(combos, 1):
            row = synthetic_row(
                params["distance_frac"],
                params["inclination_deg"],
                params["azimuth_deg"],
                params["roll_deg"],
                params["offset_row_frac"],
                params["offset_col_frac"],
                params["sun_elevation_deg"],
                pane_px,
            )
            img = synth_render.render_synthetic_pane(row, pane_px)
            d = ImageDraw.Draw(img)
            for i, line in enumerate(caption_lines(params)):
                d.text((6, pane_px - 34 + i * 14), line, fill=CAPTION_COLOR)
            fname = filename_for(params)
            img.save(images_dir / fname)
            writer.writerow([fname, *[params[n] for n, _ in AXES]])
            if n % 200 == 0 or n == len(combos):
                print(f"[synth-sweep] {n}/{len(combos)}")

    print(f"[synth-sweep] {len(combos)} images -> {out_dir}")
    return out_dir
