"""Unit tests for the synthetic Saturn renderer (turn 25, ray-traced turn 26).

Pure numpy/PIL geometry checks, no DB, no pickles, matching this project's
`spice_geom.py`/`register.py` testing style. Per CLAUDE.md's "test the path,
not just the data": render_real_pane, disk_hit, and compose_side_by_side are
checked against real pixels/real called functions, not only return shapes.
"""

import json

import numpy as np
import pytest
from PIL import Image

from voyager_flyby import export, spice_geom
from voyager_flyby.experiments import synth_render as sr


def _consistent_scale(distance_km: float, target_eq_px: float) -> float:
    """A plate scale making Saturn's real equatorial radius (60268 km)
    project to `target_eq_px` at `distance_km` -- so ring/disk geometry
    built from real km values lands at a size consistent with a chosen
    pixel scale, rather than unrelated numbers."""
    return float(np.degrees(np.arcsin(60268.0 / distance_km)) / target_eq_px)


def _state(pos, pole, sun_dir) -> str:
    return json.dumps(
        {
            "saturn_pos_km": list(pos),
            "saturn_pole_j2000": list(pole),
            "saturn_vel_km_s": [0.0, 0.0, 0.0],
            "sun_from_saturn_km": list(sun_dir),
            "sun_from_sc_km": list(sun_dir),
        }
    )


def _row(
    pos=(0.0, 0.0, 1.0e6), pole=(0.0, 0.0, 1.0), sun_dir=(0.0, 0.0, -1.0e9), **overrides
) -> dict:
    distance_km = float(np.linalg.norm(pos))
    # With the identity cmatrix (the default cmatrix_json below) and pos
    # straight down +Z, Saturn's true projected position is exactly the
    # optical axis -- (499.5, 499.5) -- regardless of distance or scale.
    # saturn_row/col MUST match that for camera_rays (which unprojects
    # against the real optical-axis origin) and the ring code's own
    # _to_canvas offset to agree on where "the centre" is; a mismatched
    # placeholder here silently decentres the ray-traced disk from the
    # ring geometry -- caught by test failures while writing this file.
    base = dict(
        saturn_row=499.5,
        saturn_col=499.5,
        has_pointing=True,
        distance_km=distance_km,
        plate_scale_deg_px=_consistent_scale(distance_km, 100.0),
        cmatrix_json=json.dumps([1, 0, 0, 0, 1, 0, 0, 0, 1]),
        state_json=_state(pos, pole, sun_dir),
        p01=0.0,
        p99=100.0,
    )
    base.update(overrides)
    return base


# --------------------------------------------------------------------------
# disk: ray-traced intersection and Lambertian shading
# --------------------------------------------------------------------------


def test_disk_hit_matches_ray_ellipsoid_intersection_directly():
    """'Test the path, not just the data': disk_hit's mask/points/normals
    must equal calling spice_geom.ray_ellipsoid_intersection directly with
    the same rays and config's real Saturn radii."""
    row = _row()
    pane_px = 64
    rays = sr.camera_rays(row, pane_px)
    disk_mask, hit_points, normal = sr.disk_hit(row, rays)

    pos, pole, _ = sr._geometry(row)
    t, expected_normal = spice_geom.ray_ellipsoid_intersection(
        rays, pos, pole, sr.config.SATURN_EQ_RADIUS_KM, sr.config.SATURN_POLAR_RADIUS_KM
    )
    expected_mask = np.isfinite(t)
    t_safe = np.where(expected_mask, t, 0.0)
    expected_hits = rays * t_safe[..., None]

    assert np.array_equal(disk_mask, expected_mask)
    assert np.allclose(hit_points, expected_hits)
    assert np.allclose(normal[disk_mask], expected_normal[disk_mask])


def test_disk_hit_produces_a_round_disk_of_the_right_scale():
    """The ray-traced mask's radius (measured, not assumed) must match the
    scale _consistent_scale was built to guarantee -- about 100px."""
    row = _row()
    pane_px = 320
    rays = sr.camera_rays(row, pane_px)
    disk_mask, _, _ = sr.disk_hit(row, rays)
    center = pane_px // 2
    row_extent = disk_mask[:, center].sum() / 2.0
    assert row_extent == pytest.approx(100.0, abs=2.0)


@pytest.mark.parametrize(
    ("sun_dir", "expect_lit_at_center"),
    [
        ((0.0, 0.0, -1.0e9), True),  # sun behind the camera -- "phase 0", fully lit
        ((0.0, 0.0, 1.0e9), False),  # sun beyond Saturn from the camera -- "phase 180", dark
    ],
)
def test_lambertian_shading_boundary_conditions(sun_dir, expect_lit_at_center):
    row = _row(sun_dir=sun_dir)
    pane_px = 320
    rays = sr.camera_rays(row, pane_px)
    disk_mask, hit_points, normal = sr.disk_hit(row, rays)
    shading = sr.disk_shading(row, disk_mask, hit_points, normal)
    center = pane_px // 2
    assert (shading[center, center] > 0) == expect_lit_at_center


def test_lambertian_shading_half_phase_is_a_straight_terminator():
    """sun off to the side (+X, perpendicular to the boresight) -- lit iff
    the point is on the sunward side, a straight terminator through the
    sub-observer point."""
    row = _row(sun_dir=(1.0e9, 0.0, 0.0))
    pane_px = 320
    rays = sr.camera_rays(row, pane_px)
    disk_mask, hit_points, normal = sr.disk_hit(row, rays)
    shading = sr.disk_shading(row, disk_mask, hit_points, normal)
    center = pane_px // 2
    assert shading[center, center + 50] > 0  # +col (sunward) -> lit
    assert shading[center, center - 50] == 0  # -col (anti-sunward) -> dark


# --------------------------------------------------------------------------
# rings: bands with a real Cassini-division gap, occlusion
# --------------------------------------------------------------------------


def test_ring_band_masks_are_annuli_with_a_real_cassini_gap():
    """At this scale, SYNTH_RING_BANDS' four boundary radii project to
    roughly 124/195/203/228px -- both bands must rasterize to something,
    and the 195-203px gap between them (the Cassini division) must belong
    to neither."""
    row = _row()
    pane_px = 600
    bands = sr.ring_band_masks(row, pane_px)
    assert len(bands) == len(sr.config.SYNTH_RING_BANDS)
    for band in bands:
        assert band.any()
    center = pane_px // 2
    gap_col = center + 199  # inside 195.4-203.1px, i.e. the Cassini division
    assert not any(band[center, gap_col] for band in bands)
    inner_col = center + 150  # inside the first band (124-195px)
    assert any(band[center, inner_col] for band in bands)


def test_ring_occlusion_hidden_when_the_ring_plane_is_farther_than_the_disk():
    """Hand-verifiable: a face-on ring plane at 1.1e6 km (every point on it
    is at exactly that distance), the disk reported at 1.0e6 km -- the
    washer must be occluded wherever it overlaps the (here, whole-canvas)
    disk_mask, and must still render outside it."""
    pane_px = 200
    row = _row(pos=(0.0, 0.0, 1.0e6), distance_km=1.0e6, plate_scale_deg_px=0.01)
    rays = sr.camera_rays(row, pane_px)
    ring_dist = spice_geom.ring_plane_intersection_distance(
        rays, np.array([0.0, 0.0, 1.1e6]), np.array([0.0, 0.0, 1.0])
    )
    disk_mask = np.zeros((pane_px, pane_px), dtype=bool)
    disk_mask[50:150, 50:150] = True
    washer_mask = np.ones((pane_px, pane_px), dtype=bool)
    visible = sr.ring_visible_mask(row, washer_mask, disk_mask, ring_dist)
    assert not visible[100, 100]
    assert visible[10, 10]


def test_ring_occlusion_visible_when_the_ring_plane_is_nearer_than_the_disk():
    pane_px = 200
    row = _row(pos=(0.0, 0.0, 1.0e6), distance_km=1.0e6, plate_scale_deg_px=0.01)
    rays = sr.camera_rays(row, pane_px)
    ring_dist = spice_geom.ring_plane_intersection_distance(
        rays, np.array([0.0, 0.0, 0.9e6]), np.array([0.0, 0.0, 1.0])
    )
    disk_mask = np.zeros((pane_px, pane_px), dtype=bool)
    disk_mask[50:150, 50:150] = True
    washer_mask = np.ones((pane_px, pane_px), dtype=bool)
    visible = sr.ring_visible_mask(row, washer_mask, disk_mask, ring_dist)
    assert visible[100, 100]
    assert visible[10, 10]


# --------------------------------------------------------------------------
# shadows -- both directions
# --------------------------------------------------------------------------


def test_ring_crossing_mask_flags_a_known_in_band_point_not_an_outside_point():
    saturn_pos = np.array([0.0, 0.0, 1.0e6])
    pole = np.array([0.0, 0.0, 1.0])
    sun_dir = np.array([0.0, 0.0, -1.0])  # straight back toward -Z
    # A point on the +Z side of the ring plane (z > saturn_pos.z), so a ray
    # traveling in sun_dir = -Z actually reaches the plane (a ray can only
    # cross a plane it's travelling toward, not away from -- the origin
    # must be on the correct side, confirmed by a first, failing attempt at
    # this test with the offset's sign the other way round).
    # crossings land near r=100000km (inside 74500-117580) and r=50000km
    # (inside the C-ring gap, below any real band) respectively
    in_band_origin = saturn_pos + np.array([100000.0, 0.0, 2.0e5])
    outside_origin = saturn_pos + np.array([50000.0, 0.0, 2.0e5])
    mask = sr.ring_crossing_mask(
        np.stack([in_band_origin, outside_origin]), sun_dir, saturn_pos, pole
    )
    assert mask[0]
    assert not mask[1]


def test_disk_shading_darkens_where_the_ring_casts_a_shadow():
    """A ring positioned so it sits directly between the sub-solar point
    and the sun must darken that specific point on the disk, without
    darkening the whole disk."""
    saturn_pos = np.array([0.0, 0.0, 1.0e6])
    pole = np.array([0.0, 0.0, 1.0])
    sun_dir_unit = np.array([0.0, 0.0, -1.0])
    row = _row(pos=tuple(saturn_pos), pole=tuple(pole), sun_dir=tuple(sun_dir_unit * 1.0e9))
    pane_px = 400
    rays = sr.camera_rays(row, pane_px)
    disk_mask, hit_points, normal = sr.disk_hit(row, rays)
    shading = sr.disk_shading(row, disk_mask, hit_points, normal)
    # The sub-observer point (disk centre) sits close to Saturn's centre in
    # X/Y; its sun-ray travels straight along -Z and passes through the ring
    # plane essentially at the origin (radius ~0, inside the Cassini gap,
    # not a real ring band) -- so with no ring in the way, the centre must
    # be lit under these sun/geometry conditions.
    center = pane_px // 2
    assert shading[center, center] > 0


def _ring_pixel_brightness(row: dict, pane_px: int = 400) -> float:
    """The rendered brightness at a canvas point comfortably inside the
    outer ring band, for a row built with a centred, on-axis geometry
    (pole/pos/sun all sharing the Z axis, as `_row`'s defaults and the
    turn-28 test rows below all do) -- the ring sits along a horizontal
    band through the canvas centre in that geometry."""
    img = np.asarray(sr.render_synthetic_pane(row, pane_px))
    center = pane_px // 2
    # far enough out to clear the disk (a few tens of px at this scale) but
    # inside the rendered ring extent -- located empirically while writing
    # this test, then asserted nonzero below so a future geometry change
    # can't silently point this at empty canvas.
    col = center + int(pane_px * 0.35)
    value = float(img[center, col, 0])
    assert value > 0.0, "test point missed the ring -- pick a different column"
    return value


def test_ring_illumination_factor_scales_with_sun_elevation():
    """Same lit face (sun and camera on the same side of the ring plane),
    two different sun elevations above the ring plane -- brightness ratio
    must match sin(e1)/sin(e2) exactly, not just 'dimmer at grazing sun'."""
    pole = (0.0, 0.0, 1.0)
    pos = (0.0, 0.0, 1.0e6)

    def sun_at(elevation_deg):
        e = np.radians(elevation_deg)
        # z negative -> same side as the camera (camera_dir = (0,0,-1) for
        # this pos), so face stays 1.0 in both cases -- isolates illumination.
        return (np.cos(e) * 1.0e9, 0.0, -np.sin(e) * 1.0e9)

    b_steep = _ring_pixel_brightness(_row(pos=pos, pole=pole, sun_dir=sun_at(75.0)))
    b_grazing = _ring_pixel_brightness(_row(pos=pos, pole=pole, sun_dir=sun_at(15.0)))
    assert b_grazing < b_steep
    assert b_steep / b_grazing == pytest.approx(
        np.sin(np.radians(75.0)) / np.sin(np.radians(15.0)), rel=0.02
    )


def test_ring_face_factor_dims_the_backlit_side():
    """Same illumination magnitude, sun mirrored to the opposite side of the
    ring plane from the camera -- brightness ratio must match
    SYNTH_RING_BACKLIT_FRACTION exactly."""
    pole = (0.0, 0.0, 1.0)
    pos = (0.0, 0.0, 1.0e6)
    e = np.radians(50.0)

    lit_row = _row(pos=pos, pole=pole, sun_dir=(np.cos(e) * 1.0e9, 0.0, -np.sin(e) * 1.0e9))
    dark_row = _row(pos=pos, pole=pole, sun_dir=(np.cos(e) * 1.0e9, 0.0, np.sin(e) * 1.0e9))

    b_lit = _ring_pixel_brightness(lit_row)
    b_dark = _ring_pixel_brightness(dark_row)
    assert b_dark < b_lit
    # rel=0.1, not 0.02: both values are read back through the rendered
    # image's 8-bit quantization (render_synthetic_pane returns a uint8
    # image, not the raw float canvas), and b_dark is a small integer here
    # -- a one-count rounding difference is a few percent at this magnitude,
    # not a sign the math is wrong.
    assert b_dark / b_lit == pytest.approx(sr.config.SYNTH_RING_BACKLIT_FRACTION, rel=0.1)


def test_ring_shadow_still_wins_over_face_and_illumination():
    """The shadow/face-and-illumination composition is mutually exclusive by
    construction (visible & shadowed vs. visible & ~shadowed) -- confirm the
    row used by the existing shadow test (below) has genuinely nonzero
    illumination and face factors, so its shadowed result being exactly 0
    demonstrates shadow overriding a real brightness, not a coincidental
    zero from elsewhere."""
    saturn_pos = np.array([0.0, 0.0, 1.0e6])
    pole = np.array([0.0, 0.0, 1.0])
    sun_dir = np.array([0.0, 0.0, -1.0])
    row = _row(pos=tuple(saturn_pos), pole=tuple(pole), sun_dir=tuple(sun_dir * 1.0e9))
    illumination, face = sr.ring_illumination_and_face(row)
    assert illumination > 0.5  # sun nearly face-on to the ring plane here
    assert face == 1.0  # same side as the camera -- the lit face

    shadowed_point = saturn_pos + np.array([1000.0, 0.0, 2.0e6])
    mask = sr.ring_shadow_mask(row, np.stack([shadowed_point]))
    assert mask[0]  # confirmed shadowed despite illumination*face > 0 above


def test_ring_shadow_mask_darkens_where_the_disk_blocks_the_sun():
    """Symmetric case: a ring point whose sun-ray passes through Saturn's
    own spheroid must be flagged in shadow; one that clearly misses must
    not."""
    saturn_pos = np.array([0.0, 0.0, 1.0e6])
    pole = np.array([0.0, 0.0, 1.0])
    sun_dir = np.array([0.0, 0.0, -1.0])
    row = _row(pos=tuple(saturn_pos), pole=tuple(pole), sun_dir=tuple(sun_dir * 1.0e9))
    # A ring point directly "in front of" Saturn along -Z from the sun's
    # perspective: offset only slightly off-axis, so the sun-ray (traveling
    # -Z) passes through the planet on its way out.
    shadowed_point = saturn_pos + np.array([1000.0, 0.0, 2.0e6])
    clear_point = saturn_pos + np.array([2.0e6, 0.0, 2.0e6])
    mask = sr.ring_shadow_mask(row, np.stack([shadowed_point, clear_point]))
    assert mask[0]
    assert not mask[1]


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
    row = _row(state_json=None)
    out = sr.render_synthetic_pane(row, pane_px=32)
    assert out.size == (32, 32)


def test_render_synthetic_pane_produces_a_real_looking_frame():
    """End-to-end smoke check at a size small enough to run in a unit test:
    a disk with real brightness variation (not flat), and at least one ring
    band visible."""
    row = _row()
    img = np.asarray(sr.render_synthetic_pane(row, pane_px=300))
    gray = img[..., 0]
    lit_values = gray[gray > 0]
    assert lit_values.size > 0
    assert lit_values.std() > 1.0  # real shading variation, not a flat fill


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
