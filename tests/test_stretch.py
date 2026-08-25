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
