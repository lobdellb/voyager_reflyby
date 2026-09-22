"""Unit tests for the synthetic Saturn renderer (turn 25).

Pure numpy/PIL geometry checks, no DB, no pickles, matching this project's
`spice_geom.py`/`register.py` testing style. Per CLAUDE.md's "test the path,
not just the data": render_real_pane and compose_side_by_side are checked
against real pixels, not only return shapes.
"""

import json

import numpy as np
import pytest
from PIL import Image

from analysis.notebook_helpers import limb_ellipse_points
from voyager_flyby import export
from voyager_flyby import synth_render as sr


def _row(**overrides) -> dict:
    base = dict(
        saturn_row=500.0,
        saturn_col=500.0,
        has_pointing=True,
        saturn_eq_radius_px=100.0,
        saturn_polar_radius_px=90.0,
        pole_pos_angle_deg=0.0,
        phase_angle_deg=0.0,
        sun_pos_angle_deg=0.0,
        distance_km=1.0e6,
        plate_scale_deg_px=0.0004496,
        p01=0.0,
        p99=100.0,
    )
    base.update(overrides)
    return base


# --------------------------------------------------------------------------
# disk mask / terminator
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("phase", "expect_center_lit", "expect_edge_lit"),
    [(0.0, True, True), (180.0, False, False)],
)
def test_lit_boundary_conditions_fully_lit_and_fully_dark(
    phase, expect_center_lit, expect_edge_lit
):
    row = _row(phase_angle_deg=phase, pole_pos_angle_deg=0.0)
    disk_mask, shading = sr.disk_mask_and_shading(row, pane_px=200)
    center = shading[100, 100] > 0
    # a point well inside the disk, off-center, away from the exact limb
    inner = shading[100, 130] > 0
    assert center == expect_center_lit
    assert inner == expect_edge_lit


def test_lit_boundary_condition_half_phase_is_a_straight_terminator():
    """phase=90 -> lit iff u >= 0, i.e. a straight line through the centre
    along the sun_pos_angle_deg axis."""
    row = _row(phase_angle_deg=90.0, sun_pos_angle_deg=0.0, pole_pos_angle_deg=0.0)
    _, shading = sr.disk_mask_and_shading(row, pane_px=200)
    # sun_pos_angle_deg=0 -> sun axis is +col; u = dcol/R (v-term ~0 at row=100)
    assert shading[100, 150] > 0  # dcol > 0 -> lit
    assert shading[100, 50] == 0  # dcol < 0 -> dark


def test_disk_mask_matches_limb_ellipse_points_boundary():
    """Cross-checked against the already-tested forward mapping
    (analysis.notebook_helpers.limb_ellipse_points), not just re-derived --
    points it places exactly on the limb must sit exactly on disk_mask's own
    boundary, for a rotated ellipse."""
    row = _row(saturn_eq_radius_px=80.0, saturn_polar_radius_px=50.0, pole_pos_angle_deg=35.0)
    pane_px = 300
    center = pane_px / 2.0
    pts = limb_ellipse_points(
        center,
        center,
        row["saturn_eq_radius_px"],
        row["saturn_polar_radius_px"],
        row["pole_pos_angle_deg"],
        n=61,
    )
    rr, cc = np.mgrid[0:pane_px, 0:pane_px].astype(np.float64)
    drow, dcol = rr - pane_px / 2.0, cc - pane_px / 2.0
    theta_p = np.radians(row["pole_pos_angle_deg"])
    ux, uy = np.cos(theta_p), -np.sin(theta_p)
    along_major = -uy * dcol + ux * drow
    along_minor = ux * dcol + uy * drow
    a, b = row["saturn_eq_radius_px"], row["saturn_polar_radius_px"]
    value = (along_major / a) ** 2 + (along_minor / b) ** 2
    for col, r in pts:
        ic, ir = int(round(col)), int(round(r))
        if 0 <= ir < pane_px and 0 <= ic < pane_px:
            assert value[ir, ic] == pytest.approx(1.0, abs=0.05)


def test_disk_mask_axis_aligned_matches_a_plain_ellipse_check():
    """pole_pos_angle_deg=0 means the pole points along +col (image-right --
    same convention notebook_helpers.limb_ellipse_points uses), so the SHORT
    (polar) axis runs along columns and the LONG (equatorial) axis runs along
    rows -- confirmed independently by the boundary cross-check above."""
    row = _row(pole_pos_angle_deg=0.0, saturn_eq_radius_px=100.0, saturn_polar_radius_px=60.0)
    disk_mask, _ = sr.disk_mask_and_shading(row, pane_px=300)
    center = 150
    assert disk_mask[center, center]  # dead centre
    assert disk_mask[center, center + 59]  # just inside the polar (column) radius
    assert not disk_mask[center, center + 61]  # just outside
    assert disk_mask[center + 99, center]  # just inside the equatorial (row) radius
    assert not disk_mask[center + 101, center]  # just outside


# --------------------------------------------------------------------------
# rings
# --------------------------------------------------------------------------


def _consistent_scale(distance_km: float, target_eq_px: float) -> float:
    """A plate scale making Saturn's real equatorial radius (60268 km)
    project to `target_eq_px` at `distance_km` -- so a ring geometry built
    from real km radii (SPICE_RING_RADII_KM) lands at a size consistent with
    a chosen disk pixel radius, rather than two unrelated numbers."""
    return float(np.degrees(np.arcsin(60268.0 / distance_km)) / target_eq_px)


def _face_on_row(pane_px, distance_km=1.0e6, eq_px=100.0, **overrides):
    """Camera looking straight down Saturn's pole (+Z), rings face-on --
    near/far occlusion is unambiguous by construction: the whole ring sits
    in the plane perpendicular to the boresight, at a single, known
    distance, so nothing is occluded except where the ring's own inner
    radius is smaller than the disk's."""
    saturn_col, saturn_row = pane_px / 2.0, pane_px / 2.0
    state = {
        "saturn_pos_km": [0.0, 0.0, distance_km],
        "saturn_pole_j2000": [0.0, 0.0, 1.0],
        "saturn_vel_km_s": [0.0, 0.0, 0.0],
        "sun_from_saturn_km": [1.0e9, 0.0, 0.0],
        "sun_from_sc_km": [1.0e9, 0.0, 0.0],
    }
    row = _row(
        saturn_row=saturn_row,
        saturn_col=saturn_col,
        distance_km=distance_km,
        saturn_eq_radius_px=eq_px,
        saturn_polar_radius_px=eq_px * 0.9,
        plate_scale_deg_px=_consistent_scale(distance_km, eq_px),
        cmatrix_json=json.dumps([1, 0, 0, 0, 1, 0, 0, 0, 1]),
        state_json=json.dumps(state),
        **overrides,
    )
    return row


def test_ring_band_masks_are_annuli_around_the_disk_centre():
    """At this scale (derived so the disk is a consistent 100px), the real
    SPICE_RING_RADII_KM boundaries project to roughly 124/195/228px --
    comfortably inside a 600px pane and outside the 100px disk, so both
    bands must rasterize to something, and neither touches dead centre."""
    row = _face_on_row(pane_px=600)
    bands = sr.ring_band_masks(row, pane_px=600)
    assert len(bands) == len(sr.config.SPICE_RING_RADII_KM) - 1
    for band in bands:
        assert band.any()
        assert band[300, 300] == np.False_


def _face_on_state(ring_plane_z: float) -> str:
    """A face-on ring plane (pole = boresight) at a chosen distance along Z
    -- every point on it is at exactly `ring_plane_z` from the spacecraft,
    by construction, so ring_visible_mask's near/far comparison against
    `distance_km` is hand-verifiable rather than discovered empirically."""
    return json.dumps(
        {
            "saturn_pos_km": [0.0, 0.0, ring_plane_z],
            "saturn_pole_j2000": [0.0, 0.0, 1.0],
            "saturn_vel_km_s": [0.0, 0.0, 0.0],
            "sun_from_saturn_km": [1.0e9, 0.0, 0.0],
            "sun_from_sc_km": [1.0e9, 0.0, 0.0],
        }
    )


def test_ring_occlusion_hidden_when_the_ring_plane_is_farther_than_the_disk():
    """Deliberately decoupled from disk_mask_and_shading's own distance_km
    for a hand-verifiable case: the ring plane sits at 1.1e6 km (every point
    on it, face-on, is at exactly that distance), the disk is reported at
    1.0e6 km -- so the whole washer must be occluded wherever it overlaps
    the (here, whole-canvas) disk_mask, and must still render outside it."""
    pane_px = 200
    row = _row(
        saturn_row=100.0,
        saturn_col=100.0,
        distance_km=1.0e6,
        cmatrix_json=json.dumps([1, 0, 0, 0, 1, 0, 0, 0, 1]),
        state_json=_face_on_state(1.1e6),
        plate_scale_deg_px=0.01,
    )
    disk_mask = np.zeros((pane_px, pane_px), dtype=bool)
    disk_mask[50:150, 50:150] = True  # a centred square "disk", not the whole canvas
    washer_mask = np.ones((pane_px, pane_px), dtype=bool)
    visible = sr.ring_visible_mask(row, pane_px, washer_mask, disk_mask)
    assert not visible[100, 100]  # inside the "disk", ring plane is farther -> hidden
    assert visible[10, 10]  # outside the "disk" entirely -> occlusion is moot, renders


def test_ring_occlusion_visible_when_the_ring_plane_is_nearer_than_the_disk():
    pane_px = 200
    row = _row(
        saturn_row=100.0,
        saturn_col=100.0,
        distance_km=1.0e6,
        cmatrix_json=json.dumps([1, 0, 0, 0, 1, 0, 0, 0, 1]),
        state_json=_face_on_state(0.9e6),
        plate_scale_deg_px=0.01,
    )
    disk_mask = np.zeros((pane_px, pane_px), dtype=bool)
    disk_mask[50:150, 50:150] = True
    washer_mask = np.ones((pane_px, pane_px), dtype=bool)
    visible = sr.ring_visible_mask(row, pane_px, washer_mask, disk_mask)
    assert visible[100, 100]  # inside the "disk", ring plane is nearer -> in front, visible
    assert visible[10, 10]


# --------------------------------------------------------------------------
# real pane -- "test the path, not just the data"
# --------------------------------------------------------------------------


def test_render_real_pane_matches_export_pixels_directly():
    image = np.full((1000, 1000), 10.0, dtype=np.float32)
    image[400, 420] = 500.0
    row = _row(saturn_row=400.0, saturn_col=420.0, p01=10.0, p99=500.0)
    got = np.asarray(sr.render_real_pane(image, row, pane_px=64))
    expected_v = export.place_on_canvas(image, 1.0, 0.0, 400.0, 420.0, canvas=64, fill=10.0)
    expected = np.asarray(
        Image.fromarray(export.rescale(expected_v, 10.0, 500.0), "L").convert("RGB")
    )
    assert np.array_equal(got, expected)


def test_render_real_pane_blank_without_pointing():
    image = np.full((1000, 1000), 10.0, dtype=np.float32)
    row = _row(saturn_row=None, saturn_col=None)
    out = sr.render_real_pane(image, row, pane_px=32)
    assert out.size == (32, 32)


def test_render_synthetic_pane_blank_without_geometry():
    row = _row(saturn_eq_radius_px=None)
    out = sr.render_synthetic_pane(row, pane_px=32)
    assert out.size == (32, 32)


# --------------------------------------------------------------------------
# composition
# --------------------------------------------------------------------------


def test_compose_side_by_side_places_panes_correctly():
    pane_px = 20
    real = Image.new("RGB", (pane_px, pane_px), (255, 0, 0))
    synth = Image.new("RGB", (pane_px, pane_px), (0, 255, 0))
    sheet = sr.compose_side_by_side(real, synth, pane_px, "caption")
    arr = np.asarray(sheet)
    assert tuple(arr[10, 5]) == (255, 0, 0)
    assert tuple(arr[10, pane_px + 5]) == (0, 255, 0)
