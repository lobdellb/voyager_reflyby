"""The pedestal floor in `voyager_flyby.stretch`.

Synthetic frames with known answers -- no fixtures, no DB, no cached pickles.

The shapes tested are the four diagnosed artifact classes reduced to their
common form: a rectangular region of the frame holding a large negative value
because it was built from data that never arrived. See
`turns/12/artifact_catalog.md` §5.
"""

import numpy as np
import pytest

from voyager_flyby import config, stretch

SKY = 2.0
BRIGHT = 900.0
PEDESTAL = -180.0


def _frame(sky: float = SKY) -> np.ndarray:
    """A healthy frame: sky, with a bright disc covering ~3% of it."""
    a = np.full((1000, 1000), sky, dtype=np.float32)
    rr, cc = np.mgrid[0:1000, 0:1000]
    a[((rr - 500) ** 2 + (cc - 500) ** 2) < 100**2] = BRIGHT
    return a


def _unfloored(a: np.ndarray) -> tuple[float, float]:
    p01, p99 = np.percentile(stretch.border_roi(a), config.NORMALIZE_PERCENTILES)
    return float(p01), float(p99)


def _renders_at(value: float, p01: float, p99: float) -> float:
    """Where `value` lands on the 0-255 output scale, as the export computes it."""
    return float(np.clip((value - p01) / (p99 - p01), 0.0, 1.0) * 255)


def test_a_clean_frame_is_untouched_by_the_floor():
    """The floor must be a no-op on the 93% of frames that carry no pedestal."""
    a = _frame()
    assert stretch.percentile_thresholds(a) == _unfloored(a)


def test_a_dropout_band_no_longer_captures_the_low_threshold():
    """KI-25's shape: a full-width band of absent data."""
    a = _frame()
    a[400:500, :] = PEDESTAL  # 10% of the frame, the measured band size

    lo_before, hi_before = _unfloored(a)
    lo_after, hi_after = stretch.percentile_thresholds(a)

    assert lo_before < config.NORMALIZE_PEDESTAL_FLOOR_DN, "the band should have captured p01"
    assert lo_after == pytest.approx(SKY, abs=1.0), "p01 should now describe the sky"
    assert _renders_at(SKY, lo_before, hi_before) > 20, "sky was relevelled before the fix"
    assert _renders_at(SKY, lo_after, hi_after) < 3, "sky renders near black after it"
    assert _renders_at(PEDESTAL, lo_after, hi_after) == 0, "the band still clips to black"


def test_read_out_editing_no_longer_captures_the_low_threshold():
    """KI-27's shape: a centred read window, with both flanks absent.

    Uses the measured 3:5 window (GEOMED columns 216-780), so the geometry is
    the real one rather than a convenient one.
    """
    a = _frame()
    a[:, :216] = PEDESTAL
    a[:, 781:] = PEDESTAL

    lo_before, hi_before = _unfloored(a)
    lo_after, hi_after = stretch.percentile_thresholds(a)

    assert lo_before < config.NORMALIZE_PEDESTAL_FLOOR_DN
    assert lo_after == pytest.approx(SKY, abs=1.0)
    assert _renders_at(SKY, lo_before, hi_before) > 20
    assert _renders_at(SKY, lo_after, hi_after) < 3
    assert _renders_at(PEDESTAL, lo_after, hi_after) == 0


def test_many_thin_line_losses_are_handled_like_one_thick_one():
    """The fine-grained flavour: 25 scattered runs rather than one band."""
    a = _frame()
    for start in range(100, 900, 32):
        a[start : start + 4, :] = PEDESTAL

    lo_after, hi_after = stretch.percentile_thresholds(a)
    assert lo_after == pytest.approx(SKY, abs=1.0)
    assert _renders_at(PEDESTAL, lo_after, hi_after) == 0


def test_a_frame_that_is_almost_all_pedestal_falls_back():
    """Better today's wrong answer than a percentile over a handful of pixels.

    The 25 dc_offset frames sit below zero across the whole frame. Whether they
    belong in the film is qc's question, and the normalizer must not start
    answering it by returning thresholds from 0.4% of the ROI.
    """
    a = np.full((1000, 1000), PEDESTAL, dtype=np.float32)
    a[490:510, 490:510] = BRIGHT  # 0.04% of the frame survives the floor

    assert stretch.percentile_thresholds(a) == _unfloored(a)


def test_a_uniform_remainder_falls_back_rather_than_going_degenerate():
    """The floor must never turn a visible frame into a blank one.

    `export.rescale` renders `p99 <= p01` as an all-black frame. A frame that
    lost most of its content to a dropout and whose survivor is empty sky would
    hit exactly that, so flooring it would *remove* it from the film. Falling
    back leaves it as visible (or as bad) as it is today.
    """
    a = _frame()
    a[0:700, :] = PEDESTAL  # takes the disc with it; only uniform sky survives

    assert stretch.percentile_thresholds(a) == _unfloored(a)
    lo, hi = stretch.percentile_thresholds(a)
    assert hi > lo, "thresholds must stay non-degenerate, or the export renders black"


@pytest.mark.parametrize(
    ("fraction", "floor_applies"),
    [(config.NORMALIZE_MIN_ROI_FRACTION * 2, True), (config.NORMALIZE_MIN_ROI_FRACTION / 2, False)],
    ids=["above-the-threshold", "below-the-threshold"],
)
def test_the_fallback_boundary_is_the_configured_fraction(fraction, floor_applies):
    """Just above the configured fraction the floor applies; just below it does not.

    The survivor is deliberately non-uniform, so this exercises the fraction
    rule and not the degenerate-thresholds rule above it.
    """
    a = np.full((1000, 1000), PEDESTAL, dtype=np.float32)
    m = config.NORMALIZE_BORDER_MARGIN_PX
    rows = int(round((1000 - 2 * m) * fraction))
    a[m : m + rows, :] = SKY
    a[m : m + rows, 400:600] = BRIGHT  # so p99 > p01 among the survivors

    assert (stretch.percentile_thresholds(a) != _unfloored(a)) is floor_applies


@pytest.mark.parametrize(
    "build",
    [
        lambda a: a,
        lambda a: _with(a, (slice(400, 500), slice(None))),
        lambda a: _with(a, (slice(None), slice(0, 216))),
        lambda a: _with(a, (slice(0, 700), slice(None))),
    ],
    ids=["clean", "band", "edited", "leading-loss"],
)
def test_the_floor_is_one_sided(build):
    """It can darken a frame and must never brighten one.

    This is the property that makes the change safe to apply to all 14,486
    frames without reviewing them: discarding the lowest pixels can only raise
    p01, and a higher p01 can only move a given DN value down the output scale.
    """
    a = build(_frame())
    lo_before, hi_before = _unfloored(a)
    lo_after, hi_after = stretch.percentile_thresholds(a)

    assert lo_after >= lo_before
    assert _renders_at(SKY, lo_after, hi_after) <= _renders_at(SKY, lo_before, hi_before) + 1e-6


def _with(a: np.ndarray, where) -> np.ndarray:
    a = a.copy()
    a[where] = PEDESTAL
    return a


def test_border_roi_matches_the_configured_margin():
    a = np.zeros((1000, 1000), dtype=np.float32)
    m = config.NORMALIZE_BORDER_MARGIN_PX
    assert stretch.border_roi(a).shape == (1000 - 2 * m, 1000 - 2 * m)
    assert stretch.border_roi(a, 100).shape == (800, 800)


# --------------------------------------------------------------------------
# the white point, taken inside the predicted subject (KI-12, turn 16)
# --------------------------------------------------------------------------


def _scene(radius: float, at: tuple[float, float] = (500.0, 500.0)) -> np.ndarray:
    """Sky with noise, plus a bright disc of `radius` at `at` with a brighter core.

    The sky carries noise because a noiseless one makes `p01 == p99` on a frame
    whose subject is under 1% -- which is a real pathology, but it is
    `percentile_thresholds`' own degenerate-fallback case and not what these
    tests are about.
    """
    rng = np.random.default_rng(11)
    a = (SKY + rng.normal(0.0, 1.5, (1000, 1000))).astype(np.float32)
    rr, cc = np.mgrid[0:1000, 0:1000]
    d = np.hypot(rr - at[0], cc - at[1])
    a[d < radius] = BRIGHT
    a[d < 0.6 * radius] = BRIGHT * 1.5
    return a


def test_a_small_subject_no_longer_lets_the_white_point_land_on_sky():
    """KI-12, and the camera-cut clipping of turns/15 §8.

    A disc covering ~0.8% of the frame -- the measured wide-angle case right
    after the cut. The whole-frame p99 sits on sky, so the disc clips; the
    subject percentile puts it on the planet.
    """
    a = _scene(50.0)  # pi*50^2 / 1e6 = 0.8% of the frame
    _, whole = stretch.percentile_thresholds(a)
    better = stretch.upper_threshold(a, whole, 500.0, 500.0, 50.0)

    assert whole < BRIGHT, "the whole-frame p99 should be sitting on sky"
    assert better > whole, "the subject percentile must raise the white point"
    assert _renders_at(BRIGHT, SKY, whole) == 255, "the disc clips today"
    assert _renders_at(BRIGHT, SKY, better) < 255, "and must not after the fix"


def test_a_healthy_frame_barely_moves():
    """Calibration target: p98 inside the mask reproduces the whole-frame p99.

    Measured across 78 real frames where the ring system covers 15-85% of the
    frame, the median ratio is 1.00. This asserts the same property on a
    synthetic frame so a change to the constant is caught.
    """
    a = _scene(320.0)  # ring-system mask covers ~52% of the frame
    _, whole = stretch.percentile_thresholds(a)
    better = stretch.upper_threshold(a, whole, 500.0, 500.0, 320.0 / config.NORMALIZE_SUBJECT_RADII)
    assert better == pytest.approx(whole, rel=0.25)


@pytest.mark.parametrize(
    ("radius", "row", "col"),
    [(50.0, 500.0, 500.0), (320.0, 500.0, 500.0), (200.0, 40.0, 960.0), (4000.0, 500.0, 9000.0)],
    ids=["small", "large", "near-edge", "far-off-frame"],
)
def test_the_white_point_is_one_sided(radius, row, col):
    """It can darken a frame and must never brighten one.

    This is what makes it safe to apply to all 14,468 frames without reviewing
    them, exactly as turn 13's pedestal floor was at the other end.
    """
    a = _scene(min(radius, 300.0))
    _, whole = stretch.percentile_thresholds(a)
    assert stretch.upper_threshold(a, whole, row, col, radius) >= whole


def test_missing_geometry_falls_back_to_the_whole_frame():
    a = _scene(120.0)
    _, whole = stretch.percentile_thresholds(a)
    assert stretch.upper_threshold(a, whole, None, None, None) == whole
    assert stretch.upper_threshold(a, whole, 500.0, 500.0, 0.0) == whole


def test_a_subject_almost_entirely_off_frame_falls_back():
    """Too few predicted-subject pixels inside the frame to take a percentile."""
    a = _scene(120.0)
    _, whole = stretch.percentile_thresholds(a)
    assert stretch.upper_threshold(a, whole, -5000.0, -5000.0, 30.0) == whole


def test_the_subject_mask_reaches_the_ring_system():
    m = stretch.subject_mask((1000, 1000), 500.0, 500.0, 100.0)
    assert m[500, 500]
    assert m[500, 500 + int(2.0 * 100)], "should include the rings at 2.0 radii"
    assert not m[500, 500 + int(2.6 * 100)], "should stop beyond the A ring"
