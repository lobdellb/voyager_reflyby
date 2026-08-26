"""The pointing-contradiction guard (`KI-16`).

Synthetic frames with known answers -- no fixtures, no DB, no cached pickles.

The cases that matter are the ones where the guard must *not* fire: a predicted
centre thousands of pixels off the frame is normal near closest approach, and a
frame legitimately showing only Saturn's rings is real, wanted imagery
(`KI-12`). A guard that "fixes" those has broken them.
"""

import numpy as np
import pytest

from voyager_flyby import config, pointing_check

SIZE = config.EXPORT_SOURCE_SIZE
SKY = 2.0
BRIGHT = 900.0


def _frame(subject_at: tuple[float, float] | None = None, radius: float = 110.0) -> np.ndarray:
    """Sky plus optional noise, with a bright disc at `subject_at`."""
    rng = np.random.default_rng(4)
    a = (SKY + rng.normal(0.0, 1.0, (SIZE, SIZE))).astype(np.float32)
    if subject_at is not None:
        rr, cc = np.mgrid[0:SIZE, 0:SIZE]
        a[((rr - subject_at[0]) ** 2 + (cc - subject_at[1]) ** 2) < radius**2] = BRIGHT
    return a


# --------------------------------------------------------------------------
# gate 1: does the predicted disc touch the frame at all
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("row", "col", "radius", "misses"),
    [
        (500, 500, 120, False),  # dead centre
        (500, 1400, 120, True),  # off the right edge by more than its radius
        (500, 1050, 120, False),  # off the edge but the disc still reaches in
        (-4000, 500, 4500, False),  # near closest approach: centre far off, disc covers everything
        (5000, 5000, 1000, True),  # corner case: diagonal distance, not per-axis
        (5000, 5000, 7000, False),  # same corner, radius long enough to reach
    ],
)
def test_disc_misses_frame(row, col, radius, misses):
    assert pointing_check.disc_misses_frame(row, col, radius) is misses


def test_ki12s_faint_ring_frame_reaches_gate_1_and_is_saved_by_gate_3():
    """`C3494104` at its real geometry: centre (544, 5234), radius 4087 px.

    It is a valid, deliberately-kept faint ring frame (`KI-12`) and the guard
    must not touch it. Gate 1 does *not* save it -- the disc really does fall
    short of the frame by 147 px -- so this is the case that proves gate 1 alone
    is not a sufficient test, and that the offset-in-radii gate is carrying real
    weight rather than decorating an already-safe rule.

    Its bright content sits ~1.3 predicted radii from the predicted centre,
    which the ring system spans comfortably.
    """
    assert pointing_check.disc_misses_frame(544, 5234, 4087)

    v = pointing_check.contradicts_pixels(_frame((657.0, 24.0), 90.0), 544.0, 5234.0, 4087.0)
    assert not v.contradicted
    assert v.offset_radii == pytest.approx(1.28, abs=0.1)


# --------------------------------------------------------------------------
# gate 2: is there a subject at all
# --------------------------------------------------------------------------


def test_bright_subject_finds_a_disc_and_locates_it():
    frac, row, col = pointing_check.bright_subject(_frame((400.0, 600.0)))
    assert row == pytest.approx(400.0, abs=5.0)
    assert col == pytest.approx(600.0, abs=5.0)
    assert frac == pytest.approx(np.pi * 110**2 / (SIZE - 40) ** 2, rel=0.1)


def test_bright_subject_finds_nothing_in_empty_sky():
    frac, row, col = pointing_check.bright_subject(_frame(None))
    assert frac < config.POINTING_CONTRADICTION_MIN_BRIGHT_FRACTION
    assert row is None and col is None


def test_a_constant_frame_does_not_divide_by_zero():
    frac, row, col = pointing_check.bright_subject(np.full((SIZE, SIZE), 7.0, dtype=np.float32))
    assert (frac, row, col) == (0.0, None, None)


def test_a_dropout_band_does_not_move_the_baseline():
    """The threshold is robust for the reason `bands.py` documents.

    A full-width negative band is the darkest thing in the frame and a mean
    would chase it. If it moved the baseline, the sky would start clearing the
    bright threshold and the centroid would become meaningless.
    """
    a = _frame((400.0, 600.0))
    a[700:800, :] = -180.0  # KI-25's band, at its measured depth
    frac, row, col = pointing_check.bright_subject(a)
    assert row == pytest.approx(400.0, abs=5.0)
    assert col == pytest.approx(600.0, abs=5.0)
    assert frac < 0.1, "the band must not be counted as subject"


# --------------------------------------------------------------------------
# the whole rule
# --------------------------------------------------------------------------


def test_a_fresh_but_wrong_solution_is_contradicted():
    """KI-16's shape, at C3355517's measured geometry.

    SPICE puts Saturn at row 3256 with a 125 px radius; the picture has a disc
    at the frame centre.
    """
    v = pointing_check.contradicts_pixels(_frame((500.0, 500.0), 125.0), 3256.0, 812.0, 125.0)
    assert v.contradicted
    assert v.offset_radii > config.POINTING_CONTRADICTION_MIN_RADII
    assert v.bright_fraction > config.POINTING_CONTRADICTION_MIN_BRIGHT_FRACTION


def test_a_frame_that_really_is_empty_is_not_contradicted():
    """SPICE says Saturn is elsewhere and the frame agrees. Nothing to report."""
    v = pointing_check.contradicts_pixels(_frame(None), 3256.0, 812.0, 125.0)
    assert not v.contradicted
    assert v.offset_radii is None


def test_a_subject_near_the_prediction_is_not_contradicted():
    """The legitimate case: Saturn is off-frame and we are seeing its rings.

    The subject sits ~2 predicted radii from the predicted centre, which the
    ring system easily spans -- Saturn's A ring reaches 2.27 equatorial radii.
    """
    v = pointing_check.contradicts_pixels(_frame((900.0, 900.0), 200.0), 1600.0, 1600.0, 700.0)
    assert not v.contradicted
    assert v.offset_radii < config.POINTING_CONTRADICTION_MIN_RADII


def test_a_disc_in_frame_is_never_contradicted_however_odd_the_pixels():
    """Gate 1 confines the guard to the case it can prove.

    Where the prediction says the disc is in frame, a disagreement is a matter
    of degree (`KI-5`) and this module declines to have an opinion.
    """
    v = pointing_check.contradicts_pixels(_frame((100.0, 100.0), 125.0), 500.0, 500.0, 125.0)
    assert not v.contradicted
    assert v.bright_fraction is None, "gate 1 should short-circuit before reading pixels"


def test_a_missing_radius_is_not_contradicted():
    assert not pointing_check.contradicts_pixels(_frame(None), 500.0, 500.0, None).contradicted


def test_the_verdict_carries_its_evidence():
    """Both numbers are stored per frame, so the decision stays auditable."""
    v = pointing_check.contradicts_pixels(_frame((500.0, 500.0), 125.0), 3256.0, 812.0, 125.0)
    assert v.bright_fraction is not None and v.offset_radii is not None
    assert v.offset_radii == pytest.approx(np.hypot(3256 - 500, 812 - 500) / 125, rel=0.05)
