"""Unit tests for the pure geometry maths. No kernels required."""

import numpy as np
import pytest

from voyager_flyby import spice_geom as sg

IDENTITY = np.eye(3)
NA_SCALE = 0.0004496  # deg/px, GEOMED narrow angle
ORIGIN = (499.5, 499.5)


def test_boresight_projects_to_the_optical_axis():
    assert sg.project_to_pixel(IDENTITY, [0.0, 0.0, 1.0], NA_SCALE, ORIGIN) == pytest.approx(ORIGIN)


def test_known_offaxis_angle_lands_at_the_expected_pixel():
    """Locks in col = origin + x-angle/scale, row = origin + y-angle/scale."""
    offset_deg = 0.01
    z = 1.0
    x = z * np.tan(np.radians(offset_deg))
    col, row = sg.project_to_pixel(IDENTITY, [x, 0.0, z], NA_SCALE, ORIGIN)
    assert col - ORIGIN[0] == pytest.approx(offset_deg / NA_SCALE)
    assert row == pytest.approx(ORIGIN[1])

    col, row = sg.project_to_pixel(IDENTITY, [0.0, x, z], NA_SCALE, ORIGIN)
    assert col == pytest.approx(ORIGIN[0])
    assert row - ORIGIN[1] == pytest.approx(offset_deg / NA_SCALE)


def test_positive_camera_x_is_right_and_positive_y_is_down():
    col, _ = sg.project_to_pixel(IDENTITY, [1.0, 0.0, 100.0], NA_SCALE, ORIGIN)
    assert col > ORIGIN[0]
    _, row = sg.project_to_pixel(IDENTITY, [0.0, 1.0, 100.0], NA_SCALE, ORIGIN)
    assert row > ORIGIN[1]


def test_behind_the_camera_returns_none():
    assert sg.project_to_pixel(IDENTITY, [0.0, 0.0, -1.0], NA_SCALE, ORIGIN) is None
    assert sg.project_to_pixel(IDENTITY, [0.0, 0.0, 0.0], NA_SCALE, ORIGIN) is None


def test_offframe_positions_are_returned_not_clipped():
    """Near closest approach Saturn's centre is legitimately far outside the frame."""
    z = 1.0
    x = z * np.tan(np.radians(2.0))  # ~4450 px at NA scale
    col, _ = sg.project_to_pixel(IDENTITY, [x, 0.0, z], NA_SCALE, ORIGIN)
    assert col > 4000


def test_cmatrix_rotation_is_applied():
    """A 90-degree rotation about camera Y moves a +X sky vector onto the boresight."""
    c, s = np.cos(np.pi / 2), np.sin(np.pi / 2)
    cmat = np.array([[c, 0.0, -s], [0.0, 1.0, 0.0], [s, 0.0, c]])
    assert sg.project_to_pixel(cmat, [1.0, 0.0, 0.0], NA_SCALE, ORIGIN) == pytest.approx(ORIGIN)


@pytest.mark.parametrize(
    ("tip", "expected"),
    [((10.0, 0.0), 0.0), ((0.0, -10.0), 90.0), ((-10.0, 0.0), 180.0), ((0.0, 10.0), 270.0)],
)
def test_position_angle_is_ccw_from_image_right_with_row_flipped(tip, expected):
    """Row increases downward, so 90 degrees must be visually UP."""
    assert sg.position_angle(100.0, 100.0, 100.0 + tip[0], 100.0 + tip[1]) == pytest.approx(
        expected
    )


def test_angle_between():
    assert sg.angle_between([1, 0, 0], [0, 1, 0]) == pytest.approx(90.0)
    assert sg.angle_between([1, 0, 0], [-1, 0, 0]) == pytest.approx(180.0)
    assert sg.angle_between([1, 0, 0], [2, 0, 0]) == pytest.approx(0.0)
    with pytest.raises(ValueError):
        sg.angle_between([0, 0, 0], [1, 0, 0])


def test_angular_radius_matches_the_poc_number():
    """C3317515_GEOMED: Saturn at 78.131e6 km reads ~98.3 px equatorial."""
    assert sg.angular_radius_px(60268.0, 78.131e6, NA_SCALE) == pytest.approx(98.3, abs=0.1)


def test_angular_radius_rejects_being_inside_the_body():
    with pytest.raises(ValueError):
        sg.angular_radius_px(60268.0, 1000.0, NA_SCALE)


class TestProjectedPolarRadius:
    EQ_KM, POLAR_KM, EQ_PX = 60268.0, 54364.0, 100.0

    def _b(self, lat):
        return sg.projected_polar_radius_px(self.EQ_PX, self.EQ_KM, self.POLAR_KM, lat)

    def test_equator_on_shows_full_flattening(self):
        assert self._b(0.0) == pytest.approx(self.EQ_PX * self.POLAR_KM / self.EQ_KM)

    def test_pole_on_limb_is_a_circle(self):
        assert self._b(90.0) == pytest.approx(self.EQ_PX)
        assert self._b(-90.0) == pytest.approx(self.EQ_PX)

    def test_monotonic_between(self):
        values = [self._b(lat) for lat in (0.0, 15.0, 30.0, 60.0, 90.0)]
        assert values == sorted(values)

    def test_saturn_is_visibly_oblate(self):
        """~10 px on a ~100 px disc -- the reason we store two radii."""
        assert self.EQ_PX - self._b(0.0) > 9.0


def test_ring_plane_points_lie_in_the_plane_and_at_the_right_radius():
    pole = np.array([0.0, 0.0, 1.0])
    saturn = np.array([1.0e6, 2.0e6, 3.0e6])
    pts = sg.ring_plane_points(pole, saturn, 136775.0, n=37)
    rel = pts - saturn
    assert np.allclose(np.linalg.norm(rel, axis=1), 136775.0)
    assert np.allclose(rel @ pole, 0.0, atol=1e-6)


def test_ring_plane_points_handle_a_pole_aligned_with_the_seed_axis():
    """Guards the degenerate cross-product case."""
    pts = sg.ring_plane_points([1.0, 0.0, 0.0], [0.0, 0.0, 0.0], 1000.0, n=13)
    assert np.allclose(np.linalg.norm(pts, axis=1), 1000.0)
    assert np.allclose(pts @ np.array([1.0, 0.0, 0.0]), 0.0, atol=1e-9)


# --------------------------------------------------------------------------
# unproject_pixel -- inverse of project_to_pixel (turn 25)
# --------------------------------------------------------------------------


def _rotation_matrix(axis, angle_deg):
    axis = np.asarray(axis, dtype=float)
    axis /= np.linalg.norm(axis)
    a = np.radians(angle_deg)
    c, s = np.cos(a), np.sin(a)
    x, y, z = axis
    # Rodrigues' rotation formula -- guaranteed orthonormal by construction,
    # unlike a hand-picked/row-normalized matrix (which is not a rotation).
    K = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    return np.eye(3) + s * K + (1 - c) * (K @ K)


# A non-trivial, genuinely orthonormal rotation, so a round-trip test can't
# pass by cmat happening to equal its own inverse (as IDENTITY would).
_TILTED_CMAT = (
    _rotation_matrix([0.0, 0.0, 1.0], 17.0)
    @ _rotation_matrix([0.0, 1.0, 0.0], 11.0)
    @ _rotation_matrix([1.0, 0.0, 0.0], 5.0)
)


@pytest.mark.parametrize(
    "point",
    [
        [0.0, 0.0, 1.0],
        [0.01, 0.0, 1.0],
        [0.0, -0.02, 1.0],
        [0.015, -0.008, 1.0],
    ],
)
def test_unproject_pixel_round_trips_with_project_to_pixel(point):
    """project then unproject must recover a ray parallel to the original
    direction -- this is what actually settles unproject_pixel's matrix
    orientation, not the derivation in its docstring."""
    col, row = sg.project_to_pixel(_TILTED_CMAT, point, NA_SCALE, ORIGIN)
    ray = sg.unproject_pixel(_TILTED_CMAT, col, row, NA_SCALE, ORIGIN)
    expected = np.asarray(point) / np.linalg.norm(point)
    assert np.dot(ray, expected) == pytest.approx(1.0, abs=1e-9)


def test_unproject_pixel_is_a_unit_vector():
    ray = sg.unproject_pixel(_TILTED_CMAT, 550.0, 470.0, NA_SCALE, ORIGIN)
    assert np.linalg.norm(ray) == pytest.approx(1.0)


def test_unproject_pixel_the_optical_axis_matches_boresight():
    ray = sg.unproject_pixel(IDENTITY, ORIGIN[0], ORIGIN[1], NA_SCALE, ORIGIN)
    assert ray == pytest.approx([0.0, 0.0, 1.0], abs=1e-9)


# --------------------------------------------------------------------------
# ring_plane_intersection_distance (turn 25)
# --------------------------------------------------------------------------


def test_ring_plane_intersection_distance_hand_computed_case():
    """Ring plane = XY plane at Z=1000 (pole along +Z, one plane point at
    (0,0,1000)); a ray straight down +Z from the origin must cross it at
    distance exactly 1000."""
    d = sg.ring_plane_intersection_distance([0.0, 0.0, 1.0], [0.0, 0.0, 1000.0], [0.0, 0.0, 1.0])
    assert d == pytest.approx(1000.0)


def test_ring_plane_intersection_distance_is_vectorized():
    rays = np.array([[0.0, 0.0, 1.0], [0.0, 0.0, 2.0]]) / [[1.0], [2.0]]
    d = sg.ring_plane_intersection_distance(rays, [0.0, 0.0, 500.0], [0.0, 0.0, 1.0])
    assert d == pytest.approx([500.0, 500.0])


def test_ring_plane_intersection_distance_parallel_ray_is_inf():
    d = sg.ring_plane_intersection_distance([1.0, 0.0, 0.0], [0.0, 0.0, 1000.0], [0.0, 0.0, 1.0])
    assert d == np.inf


def test_ring_plane_intersection_distance_crossing_behind_is_inf():
    """The plane is behind the ray's origin along its direction -- not a
    crossing this ray can see."""
    d = sg.ring_plane_intersection_distance([0.0, 0.0, 1.0], [0.0, 0.0, -1000.0], [0.0, 0.0, 1.0])
    assert d == np.inf


def test_ring_plane_intersection_distance_with_nonzero_origin():
    """turn 26: a ray starting away from the spacecraft (a disk surface
    point, for a shadow ray) -- distance is measured from ray_origin_ref,
    not from zero."""
    d = sg.ring_plane_intersection_distance(
        [0.0, 0.0, 1.0], [0.0, 0.0, 1000.0], [0.0, 0.0, 1.0], ray_origin_ref=[0.0, 0.0, 500.0]
    )
    assert d == pytest.approx(500.0)


# --------------------------------------------------------------------------
# ray_ellipsoid_intersection (turn 26)
# --------------------------------------------------------------------------


def test_ray_ellipsoid_intersection_sphere_case_on_axis():
    """eq_radius == polar_radius -- a plain sphere. Camera at the origin,
    body centred on +Z at distance D, ray straight down +Z: must hit the
    near side at distance D - R, with the outward normal pointing straight
    back at the camera."""
    D, R = 1000.0, 60.0
    t, normal = sg.ray_ellipsoid_intersection([0.0, 0.0, 1.0], [0.0, 0.0, D], [0.0, 0.0, 1.0], R, R)
    assert t == pytest.approx(D - R)
    assert normal == pytest.approx([0.0, 0.0, -1.0])


def test_ray_ellipsoid_intersection_oblate_on_axis_hand_case():
    """Oblate body, pole exactly along the ray: the near hit is at distance
    D - polar_radius (the short axis), not D - eq_radius -- worked by hand
    in plan.md before writing this test."""
    D, EQ, POLAR = 1.0e6, 60268.0, 54364.0
    t, normal = sg.ray_ellipsoid_intersection(
        [0.0, 0.0, 1.0], [0.0, 0.0, D], [0.0, 0.0, 1.0], EQ, POLAR
    )
    assert t == pytest.approx(D - POLAR)
    assert normal == pytest.approx([0.0, 0.0, -1.0])


def test_ray_ellipsoid_intersection_miss():
    D, R = 1000.0, 60.0
    # a ray aimed well off to the side of a body of radius 60 at distance 1000
    t, _ = sg.ray_ellipsoid_intersection([1.0, 0.0, 0.0], [0.0, 0.0, D], [0.0, 0.0, 1.0], R, R)
    assert t == np.inf


def test_ray_ellipsoid_intersection_behind_ray_origin_is_a_miss():
    t, _ = sg.ray_ellipsoid_intersection(
        [0.0, 0.0, -1.0], [0.0, 0.0, 1000.0], [0.0, 0.0, 1.0], 60.0, 60.0
    )
    assert t == np.inf


@pytest.mark.parametrize(
    "ray",
    [
        [0.0, 0.0, 1.0],
        [0.02, 0.0, 1.0],
        [0.0, -0.03, 1.0],
        [0.015, 0.02, 1.0],
    ],
)
def test_ray_ellipsoid_intersection_normal_points_outward(ray):
    """dot(normal, hit_point - centre) > 0 -- the normal must point away
    from the body, not into it, on an oblate (non-spherical) body."""
    saturn_pos = np.array([0.0, 0.0, 1.0e6])
    pole = np.array([0.1, 0.05, 0.99])
    pole = pole / np.linalg.norm(pole)
    t, normal = sg.ray_ellipsoid_intersection(ray, saturn_pos, pole, 60268.0, 54364.0)
    assert np.isfinite(t)
    hit_point = t * np.asarray(ray) / np.linalg.norm(ray)
    assert np.dot(normal, hit_point - saturn_pos) > 0.0


def test_ray_ellipsoid_intersection_is_vectorized():
    saturn_pos = np.array([0.0, 0.0, 1.0e6])
    pole = np.array([0.0, 0.0, 1.0])
    rays = np.array([[0.0, 0.0, 1.0], [0.02, 0.0, 1.0]])
    rays = rays / np.linalg.norm(rays, axis=-1, keepdims=True)
    t, normal = sg.ray_ellipsoid_intersection(rays, saturn_pos, pole, 60268.0, 54364.0)
    assert t.shape == (2,)
    assert normal.shape == (2, 3)
    assert np.all(np.isfinite(t))


# --------------------------------------------------------------------------
# rotation_between_vectors (turn 27)
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("u", "v"),
    [
        ([1.0, 0.0, 0.0], [0.0, 0.0, -1.0]),
        ([0.6, 0.8, 0.0], [0.0, 0.0, 1.0]),
        ([0.3, -0.5, 0.812], [0.1, 0.2, -0.975]),
    ],
)
def test_rotation_between_vectors_maps_u_to_v(u, v):
    u, v = np.asarray(u), np.asarray(v)
    u, v = u / np.linalg.norm(u), v / np.linalg.norm(v)
    R = sg.rotation_between_vectors(u, v)
    assert R @ u == pytest.approx(v, abs=1e-9)
    assert R @ R.T == pytest.approx(np.eye(3), abs=1e-9)  # orthonormal


def test_rotation_between_vectors_identity_when_equal():
    u = np.array([0.3, -0.6, 0.7])
    u = u / np.linalg.norm(u)
    R = sg.rotation_between_vectors(u, u)
    assert R == pytest.approx(np.eye(3))


def test_rotation_between_vectors_handles_antiparallel():
    u = np.array([0.0, 0.0, 1.0])
    v = -u
    R = sg.rotation_between_vectors(u, v)
    assert R @ u == pytest.approx(v, abs=1e-9)
    assert R @ R.T == pytest.approx(np.eye(3), abs=1e-9)


def test_rotation_between_vectors_handles_antiparallel_off_axis():
    u = np.array([0.3, 0.4, 0.86602540])
    u = u / np.linalg.norm(u)
    v = -u
    R = sg.rotation_between_vectors(u, v)
    assert R @ u == pytest.approx(v, abs=1e-9)
