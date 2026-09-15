"""Saturn's centre, found directly from an image (turn 22, `turns/22/brief.md`).

Synthetic ellipses throughout -- no images, no DB, no fixtures, same shape as
`test_register.py`. The claim this turn rests on is the partial-arc case: a
frame-to-frame correlator needs the whole subject inside its search window,
this fit does not.
"""

import numpy as np
import pytest

from voyager_flyby import limb_fit as lf

# A representative Saturn-like ellipse: oblate, a real (non-degenerate) tilt.
TRUE_ROW, TRUE_COL = 512.3, 487.9
A, B = 180.0, 150.0
POLE_PA_DEG = 35.0


def _synthetic_points(
    center_row=TRUE_ROW,
    center_col=TRUE_COL,
    a=A,
    b=B,
    pole_pa_deg=POLE_PA_DEG,
    n=180,
    angle_span=None,
    noise_px=0.0,
    seed=0,
):
    """Points exactly on (or near, with `noise_px`) the true limb -- the
    ground truth `detect_edge_points` is meant to approximate from a real
    image, but constructed directly so `fit_center` can be tested in
    isolation from edge detection.

    `angle_span=(lo, hi)` in degrees restricts the points to one arc,
    simulating a Saturn that overflows the frame everywhere else.
    """
    pts = lf.predicted_boundary_points(center_row, center_col, a, b, pole_pa_deg, n)
    if angle_span is not None:
        t = np.linspace(0.0, 360.0, n, endpoint=False)
        lo, hi = angle_span
        pts = pts[(t >= lo) & (t < hi)]
    rng = np.random.default_rng(seed)
    if noise_px:
        pts = pts + rng.normal(0.0, noise_px, pts.shape)
    return [lf.Detection(row=r, col=c, confidence=10.0) for r, c in pts]


def test_fit_center_recovers_the_true_center_from_a_full_arc():
    """The basic claim: given the true shape/rotation and points on the true
    limb, the fit finds the true centre even when started far from it."""
    points = _synthetic_points()
    result = lf.fit_center(points, TRUE_ROW + 60, TRUE_COL - 45, A, B, POLE_PA_DEG)
    assert result.status == "fit"
    assert result.fitted_row == pytest.approx(TRUE_ROW, abs=0.1)
    assert result.fitted_col == pytest.approx(TRUE_COL, abs=0.1)
    assert result.arc_coverage_deg > 350.0
    assert result.n_rejected == 0


def test_fit_center_recovers_the_true_center_from_a_partial_arc():
    """The actual claim this turn rests on: a Saturn overflowing most of the
    frame still gets a good centre from whatever quarter remains visible."""
    points = _synthetic_points(angle_span=(0.0, 90.0))  # one quarter only
    result = lf.fit_center(points, TRUE_ROW + 30, TRUE_COL - 30, A, B, POLE_PA_DEG)
    assert result.status == "fit"
    assert result.fitted_row == pytest.approx(TRUE_ROW, abs=1.0)
    assert result.fitted_col == pytest.approx(TRUE_COL, abs=1.0)
    # low coverage relative to the full-arc case, but the arc itself is 90 deg
    assert 80.0 < result.arc_coverage_deg < 100.0


def test_arc_coverage_is_near_full_circle_for_a_complete_boundary():
    points = _synthetic_points()
    result = lf.fit_center(points, TRUE_ROW, TRUE_COL, A, B, POLE_PA_DEG)
    assert result.arc_coverage_deg > 355.0


def test_fit_center_rejects_outliers_without_being_pulled_by_them():
    """Simulates a ring or a cosmic ray: a handful of points far from the true
    limb must not materially move the fit."""
    good = _synthetic_points(n=170)
    outliers = [
        lf.Detection(row=TRUE_ROW + 400, col=TRUE_COL + 400, confidence=5.0) for _ in range(15)
    ]
    result = lf.fit_center(good + outliers, TRUE_ROW, TRUE_COL, A, B, POLE_PA_DEG)
    assert result.status == "fit"
    assert result.fitted_row == pytest.approx(TRUE_ROW, abs=0.5)
    assert result.fitted_col == pytest.approx(TRUE_COL, abs=0.5)
    assert result.n_rejected >= 15


def test_fit_center_reports_insufficient_arc_when_starved_of_points():
    points = _synthetic_points(n=180, angle_span=(0.0, 5.0))  # a handful of points
    result = lf.fit_center(points, TRUE_ROW, TRUE_COL, A, B, POLE_PA_DEG)
    assert result.status == "insufficient_arc"


def test_fit_center_reports_insufficient_arc_on_no_points():
    result = lf.fit_center([], TRUE_ROW, TRUE_COL, A, B, POLE_PA_DEG)
    assert result.status == "insufficient_arc"
    assert result.fitted_row == TRUE_ROW  # falls back to the prediction, not NaN/garbage
    assert result.fitted_col == TRUE_COL


def test_fit_center_survives_points_rejected_down_to_nothing():
    """All points are outliers relative to a wildly wrong prediction -- the
    fit must not raise or produce NaN when `keep` would otherwise collapse."""
    outliers = [
        lf.Detection(row=TRUE_ROW + 5000, col=TRUE_COL + 5000, confidence=5.0) for _ in range(20)
    ]
    result = lf.fit_center(outliers, TRUE_ROW, TRUE_COL, A, B, POLE_PA_DEG)
    assert np.isfinite(result.fitted_row)
    assert np.isfinite(result.fitted_col)


def test_observed_rotation_deg_recovers_the_known_pole_angle():
    points = _synthetic_points()
    observed = lf.observed_rotation_deg(points, TRUE_ROW, TRUE_COL)
    assert observed is not None
    # eigenvector is sign-ambiguous (mod 180), same convention as pole_pa_deg
    diff = abs(observed - (POLE_PA_DEG % 180.0))
    diff = min(diff, 180.0 - diff)
    assert diff < 2.0


def test_observed_rotation_deg_none_when_starved_of_points():
    assert lf.observed_rotation_deg([], TRUE_ROW, TRUE_COL) is None


# --------------------------------------------------------------------------
# edge detection against a rendered synthetic image
# --------------------------------------------------------------------------


def _render_ellipse_image(
    center_row, center_col, a, b, pole_pa_deg, size=1000, sky=20.0, disk=800.0
):
    """A bright oblate disk on a dark background -- Saturn's actual contrast
    is far higher than this, so a synthetic step this size is conservative,
    not generous."""
    rows, cols = np.mgrid[0:size, 0:size].astype(np.float32)
    m1, m2 = lf._pole_basis(pole_pa_deg)
    dcol = cols - center_col
    drow = rows - center_row
    s1 = dcol * m1[0] + drow * m1[1]
    s2 = dcol * m2[0] + drow * m2[1]
    inside = (s1 / a) ** 2 + (s2 / b) ** 2 <= 1.0
    return np.where(inside, disk, sky).astype(np.float32)


def test_detect_edge_points_finds_the_true_boundary_on_a_rendered_disk():
    image = _render_ellipse_image(TRUE_ROW, TRUE_COL, A, B, POLE_PA_DEG)
    detections = lf.detect_edge_points(image, TRUE_ROW + 15, TRUE_COL - 10, A, B, POLE_PA_DEG)
    assert len(detections) > 150  # nearly every angle should find the step
    result = lf.fit_center(detections, TRUE_ROW + 15, TRUE_COL - 10, A, B, POLE_PA_DEG)
    assert result.status == "fit"
    assert result.fitted_row == pytest.approx(TRUE_ROW, abs=1.0)
    assert result.fitted_col == pytest.approx(TRUE_COL, abs=1.0)


def test_detect_edge_points_handles_truncation_at_the_array_edge():
    """A Saturn overflowing most of the frame: predicted centre near a
    corner, most of the limb off-array. Detection on the visible remainder
    must still work, not just fail cleanly.
    """
    size = 1000
    # centre placed so roughly one quadrant of the ellipse is on-array
    center_row, center_col = 40.0, 40.0
    image = _render_ellipse_image(center_row, center_col, A, B, POLE_PA_DEG, size=size)
    detections = lf.detect_edge_points(image, center_row, center_col, A, B, POLE_PA_DEG)
    assert 0 < len(detections) < 90, "expect roughly a quarter of 180 angles, not all and not none"
    result = lf.fit_center(detections, center_row, center_col, A, B, POLE_PA_DEG)
    assert result.status == "fit"
    assert result.fitted_row == pytest.approx(center_row, abs=1.5)
    assert result.fitted_col == pytest.approx(center_col, abs=1.5)


def test_detect_edge_points_finds_nothing_on_a_blank_frame():
    image = np.full((1000, 1000), 20.0, dtype=np.float32)
    detections = lf.detect_edge_points(image, TRUE_ROW, TRUE_COL, A, B, POLE_PA_DEG)
    assert detections == []
    result = lf.fit_center(detections, TRUE_ROW, TRUE_COL, A, B, POLE_PA_DEG)
    assert result.status == "insufficient_arc"
