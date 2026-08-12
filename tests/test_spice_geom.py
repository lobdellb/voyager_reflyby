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
