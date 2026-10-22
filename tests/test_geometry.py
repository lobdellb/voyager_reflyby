import numpy as np
import pytest

from voyager_flyby.geometry import limb_ellipse_points


def test_pole_zero_puts_the_short_axis_left_to_right():
    """`pole_pa_deg=0`: the pole points along image-up, so the ellipse's
    short (polar) axis is horizontal and its long (equatorial) axis vertical
    -- "short axis ALONG the pole direction" (image-up is (dcol, drow) = (0, -1))."""
    pts = limb_ellipse_points(
        100.0, 200.0, eq_radius_px=50.0, polar_radius_px=20.0, pole_pa_deg=0.0
    )
    cols, rows = zip(*pts, strict=True)
    assert max(cols) - min(cols) == pytest.approx(40.0, abs=0.5)  # 2 * polar_radius
    assert max(rows) - min(rows) == pytest.approx(100.0, abs=0.5)  # 2 * eq_radius


def test_pole_ninety_swaps_the_axes():
    """Rotating the pole 90 degrees swaps which axis is long vs. short."""
    pts = limb_ellipse_points(
        100.0, 200.0, eq_radius_px=50.0, polar_radius_px=20.0, pole_pa_deg=90.0
    )
    cols, rows = zip(*pts, strict=True)
    assert max(cols) - min(cols) == pytest.approx(100.0, abs=0.5)
    assert max(rows) - min(rows) == pytest.approx(40.0, abs=0.5)


def test_centre_is_the_mean_of_the_ring():
    pts = limb_ellipse_points(
        100.0, 200.0, eq_radius_px=50.0, polar_radius_px=20.0, pole_pa_deg=37.0
    )
    cols, rows = zip(*pts, strict=True)
    assert np.mean(cols) == pytest.approx(100.0, abs=0.5)
    assert np.mean(rows) == pytest.approx(200.0, abs=0.5)


def test_a_circle_is_rotation_invariant():
    """eq_radius == polar_radius: a circle, so pole_pa_deg cannot change the
    set of points (within resampling of the same parametrisation)."""
    a = limb_ellipse_points(0.0, 0.0, 30.0, 30.0, pole_pa_deg=0.0, n=361)
    b = limb_ellipse_points(0.0, 0.0, 30.0, 30.0, pole_pa_deg=55.0, n=361)
    radii_a = sorted(np.hypot(*zip(*a, strict=True)))
    radii_b = sorted(np.hypot(*zip(*b, strict=True)))
    assert np.allclose(radii_a, radii_b, atol=1e-6)
