"""Unit tests for the synthetic pose sweep (turn 27).

Pure numpy checks against real SPICE-stage formulas, no DB, no pipeline.
Per CLAUDE.md's "test the path, not just the data": the camera_pose tests
rebuild ring_opening_deg/solar_ring_opening_deg from the constructed pose
using the exact formulas stages/spice.py uses, rather than trusting the
plan's derivation on its own.
"""

import numpy as np
import pytest

from voyager_flyby import config, spice_geom
from voyager_flyby.experiments import synth_render
from voyager_flyby.experiments import synth_sweep as sweep


def _ring_opening_from_pole(pole: np.ndarray) -> float:
    """stages/spice.py's own formula: 90 - angle_between(pole, -pos), with
    pos = (0, 0, D) in this module's render frame, so -pos direction is
    always (0, 0, -1)."""
    return 90.0 - spice_geom.angle_between(pole, [0.0, 0.0, -1.0])


def _solar_ring_opening_from(pole: np.ndarray, sun: np.ndarray) -> float:
    return 90.0 - spice_geom.angle_between(pole, sun)


# --------------------------------------------------------------------------
# camera_pose -- the derivation, settled by test
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("inclination", "azimuth"),
    [(0.0, 0.0), (40.0, 0.0), (-60.0, 154.3), (80.0, 257.1), (-20.0, 51.4)],
)
def test_camera_pose_recovers_target_inclination(inclination, azimuth):
    pole, _sun = sweep.camera_pose(inclination, azimuth, roll_deg=0.0, sun_elevation_deg=15.0)
    assert _ring_opening_from_pole(pole) == pytest.approx(inclination, abs=1e-6)


@pytest.mark.parametrize(
    ("inclination", "azimuth", "elevation"),
    [(0.0, 0.0, 15.0), (40.0, 102.9, 60.0), (-60.0, 205.7, 15.0)],
)
def test_camera_pose_recovers_target_sun_elevation(inclination, azimuth, elevation):
    pole, sun = sweep.camera_pose(inclination, azimuth, roll_deg=0.0, sun_elevation_deg=elevation)
    assert _solar_ring_opening_from(pole, sun) == pytest.approx(elevation, abs=1e-6)


def test_camera_pose_azimuth_zero_aligns_camera_with_sun():
    """plan.md SS1's closed-form check: at azimuth=0, the derived phase
    angle equals |inclination - sun_elevation|."""
    for i, e in [(40.0, 15.0), (-20.0, 60.0), (0.0, 15.0)]:
        pole, sun = sweep.camera_pose(i, azimuth_deg=0.0, roll_deg=0.0, sun_elevation_deg=e)
        # pos = (0, 0, D) is "Saturn as seen from the camera", so the
        # direction from Saturn to the camera is -pos's direction = (0,0,-1)
        # -- exactly v from camera_pose's own derivation (plan.md SS1).
        cam_from_saturn = np.array([0.0, 0.0, -1.0])
        phase = spice_geom.angle_between(sun, cam_from_saturn)  # already in degrees
        assert phase == pytest.approx(abs(i - e), abs=1e-6)


def test_camera_pose_roll_moves_xy_only_and_never_touches_position():
    pole0, sun0 = sweep.camera_pose(40.0, 102.9, roll_deg=0.0, sun_elevation_deg=15.0)
    pole1, sun1 = sweep.camera_pose(40.0, 102.9, roll_deg=45.0, sun_elevation_deg=15.0)
    assert pole0[2] == pytest.approx(pole1[2], abs=1e-9)
    assert sun0[2] == pytest.approx(sun1[2], abs=1e-9)
    assert not np.allclose(pole0[:2], pole1[:2])  # roll actually did something

    row0 = sweep.synthetic_row(1.0, 40.0, 102.9, 0.0, 0.0, 0.0, 15.0, pane_px=640)
    row1 = sweep.synthetic_row(1.0, 40.0, 102.9, 45.0, 0.0, 0.0, 15.0, pane_px=640)
    assert row0["distance_km"] == pytest.approx(row1["distance_km"])
    assert row0["saturn_row"] == pytest.approx(row1["saturn_row"])
    assert row0["saturn_col"] == pytest.approx(row1["saturn_col"])


# --------------------------------------------------------------------------
# distance and sliver limit
# --------------------------------------------------------------------------


def test_distance_km_for_round_trips_through_angular_radius_px():
    pane_px = 640
    for frac in (0.1, 0.33, 1.367, 2.0):
        d_km = sweep.distance_km_for(frac, pane_px)
        got_px = spice_geom.angular_radius_px(
            config.SATURN_EQ_RADIUS_KM, d_km, config.PLATE_SCALE_NA
        )
        assert got_px == pytest.approx(frac * pane_px / 2.0, rel=1e-9)


def test_sliver_limit_uses_the_rings_not_just_the_disk():
    d_km = sweep.distance_km_for(1.0, config.SYNTH_PANE_PX)
    limit = sweep.sliver_limit_px(d_km)
    disk_only_reach = spice_geom.angular_radius_px(
        config.SATURN_EQ_RADIUS_KM, d_km, config.PLATE_SCALE_NA
    )
    disk_only_limit = config.SYNTH_PANE_PX / 2.0 + disk_only_reach - config.SYNTH_SWEEP_SLIVER_PX
    assert limit > disk_only_limit


# --------------------------------------------------------------------------
# grid, filenames
# --------------------------------------------------------------------------


def test_grid_has_the_expected_size_and_no_duplicates():
    combos = sweep.grid()
    assert len(combos) == 4 * 2 * 3 * 3 * 2 * 6 * 6 == 5184
    seen = {tuple(sorted(c.items())) for c in combos}
    assert len(seen) == len(combos)


def test_filename_for_is_unique_across_the_grid():
    names = [sweep.filename_for(p) for p in sweep.grid()]
    assert len(set(names)) == len(names)


# --------------------------------------------------------------------------
# path check
# --------------------------------------------------------------------------


def test_render_synthetic_pane_accepts_a_synthetic_row():
    row = sweep.synthetic_row(1.0, 40.0, 102.9, 0.0, 0.0, 0.0, 15.0, pane_px=200)
    img = np.asarray(synth_render.render_synthetic_pane(row, 200))
    lit = img[..., 0]
    assert lit[lit > 0].size > 0
    assert lit[lit > 0].std() > 1.0  # real shading variation, not a flat fill
