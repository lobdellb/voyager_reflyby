"""The phase correlator behind the annotation tool's auto-register button.

Synthetic frames with known answers -- no fixtures, no DB, no cached pickles.

`register.py` was the frame-to-frame `register` stage's measurement until that
stage was retired (turn 42); its chain-only functions and their tests were
removed on 2026-12-25 and are in tag `retired-code-20261225` (`HISTORY.md`).
The measured traps below come from `turns/17/brief.md` §8.
"""

import numpy as np
import pytest

from voyager_flyby import register

SIZE = 400


def _scene(shift=(0, 0), seed=3):
    """A frame, optionally displaced -- the *whole* scene moves, noise included.

    Moving only the disc while leaving the noise field stationary is not a frame
    shift: it leaves an identical background in both frames, which dominates the
    correlation and pins it at zero. That mistake is worth naming, because it is
    the same shape as the real trap in `prepare` -- anything that does not move
    between frames captures the answer.
    """
    rng = np.random.default_rng(seed)
    a = rng.normal(0.0, 1.0, (SIZE, SIZE)).astype(np.float32)
    rr, cc = np.mgrid[0:SIZE, 0:SIZE]
    a[np.hypot(rr - SIZE // 2, cc - SIZE // 2) < 60] += 20.0
    if shift != (0, 0):
        a = np.roll(np.roll(a, shift[0], axis=0), shift[1], axis=1)
    return a


def _all_valid(a):
    return np.ones(a.shape, dtype=np.float32)


def _prep(a, valid=None):
    return register.prepare_working(a, _all_valid(a) if valid is None else valid)


def _big(shift=(0, 0), scale=1.0, pedestal=0.0, seed=3):
    """A full 1000x1000 source frame with the scene shifted, scaled and offset.

    Noise fills the whole frame, as a real one does. An earlier version left
    exact zeros outside a central box, which made the robust scale collapse to
    zero -- a fixture artifact, but it did surface a real point: GEOMA's padding
    really is exact zero, and `working_patch` now treats it as invalid.
    """
    rng = np.random.default_rng(seed + 17)
    a = rng.normal(0.0, 1.0, (1000, 1000)).astype(np.float32)
    a[300:700, 300:700] = _scene(shift, seed)
    return (a * scale + pedestal).astype(np.float32)


# --------------------------------------------------------------------------
# the correlation surface
# --------------------------------------------------------------------------


def test_both_frames_of_a_pair_get_the_same_array_size():
    """The FFT requires it, so the size is chosen from the pair, not per frame."""
    from voyager_flyby import config

    assert register.work_size(0.66, 0.7) == config.REGISTER_WORK_PX_LOW
    assert register.work_size(0.66, 5.19) == config.REGISTER_WORK_PX_HIGH
    assert register.work_size(5.19, 0.66) == register.work_size(0.66, 5.19)


def test_gamma_0p25_is_the_pipeline_default():
    """`REGISTER_WHITENING_GAMMA` = 0.25, adopted after the pair/archive comparison
    that motivated `KI-34`. Not a strict improvement (the tail got worse); pin the
    value so a change to it is deliberate, not accidental.
    """
    from voyager_flyby import config

    assert config.REGISTER_WHITENING_GAMMA == 0.25


def test_gamma_zero_still_matches_the_old_formula_exactly():
    """Regression for the refactor, independent of whatever the current default is.

    `gamma=0.0` must still reproduce the exact `R / |R|` formula this replaced --
    full whitening is no longer the pipeline's default, but it is still real,
    reachable behaviour (`correlation_surface(a, b, gamma=0.0)`), and turns
    17-19's measurements were all taken there.
    """
    a, b = _scene(), _scene((9, -6))
    surface_explicit = register.correlation_surface(_prep(a), _prep(b), gamma=0.0)

    A = np.fft.rfft2(_prep(a))
    B = np.fft.rfft2(_prep(b))
    R = A * np.conj(B)
    R /= np.maximum(np.abs(R), 1e-9)
    surface_old_formula = np.fft.fftshift(np.fft.irfft2(R, s=_prep(a).shape))

    np.testing.assert_allclose(surface_explicit, surface_old_formula)


def test_gamma_interpolates_toward_unwhitened_cross_correlation():
    """`gamma=1.0` should behave like ordinary correlation, not phase correlation.

    The fixture is a zero-lock: a stationary high-frequency texture that wins at
    gamma=0. At gamma=1 amplitude is no longer discarded, so the band-limited,
    high-variance true motion dominates instead.
    """
    rng = np.random.default_rng(3)
    texture = register._boxblur(rng.normal(0, 1, (SIZE, SIZE)).astype(np.float32), 8) * 160.0
    stationary = rng.normal(0, 4.0, (SIZE, SIZE)).astype(np.float32)
    a = _prep((texture + stationary).astype(np.float32))
    b = _prep((np.roll(np.roll(texture, 9, 0), -6, 1) + stationary).astype(np.float32))

    surface = register.correlation_surface(a, b, gamma=1.0)
    n0 = surface.shape[0] // 2
    r, c = np.unravel_index(np.argmax(surface), surface.shape)
    # The surface reports the negative of b's content shift (the convention
    # `constrained_shift` and `agreement` use), so a +9,-6 roll of b's content
    # peaks at -9,+6.
    assert (r - n0, c - n0) == (-9, 6)


# --------------------------------------------------------------------------
# constrained_shift -- human-seeded, radius-bounded search (turn 31)
# --------------------------------------------------------------------------


@pytest.mark.parametrize("shift", [(0, 0), (3, -2), (-5, 4)])
def test_constrained_shift_recovers_a_shift_inside_the_window(shift):
    """A seed close to the true shift, with a radius covering it, recovers it."""
    res = register.constrained_shift(
        _prep(_scene()), _prep(_scene(shift)), -shift[0], -shift[1], 6.0
    )
    assert (-res.drow, -res.dcol) == pytest.approx(shift, abs=0.6)


def test_constrained_shift_is_blind_to_the_true_peak_outside_its_window():
    """Seeded far from the true shift with a radius too small to reach it, the
    window's own best point wins -- never silently finds the true answer by
    accident, and never silently returns the unexamined seed either."""
    true_shift = (40, 0)
    res = register.constrained_shift(_prep(_scene()), _prep(_scene(true_shift)), 0.0, 0.0, 6.0)
    assert -res.drow != pytest.approx(true_shift[0], abs=1.0)
    assert abs(res.drow) <= 7  # found something within the window, not the true far peak


def test_constrained_shift_reports_real_agreement_not_a_fixed_value():
    """The reported agreement must be the real correlation at the winning
    shift, not some placeholder."""
    res = register.constrained_shift(_prep(_scene()), _prep(_scene((2, -1))), -2.0, 1.0, 6.0)
    assert res.agreement > 0.5
    assert res.ok


def test_constrained_shift_handles_empty_patches():
    empty = np.zeros((32, 32), dtype=np.float32)
    res = register.constrained_shift(empty, empty, 0.0, 0.0, 6.0)
    assert res == register.PairShift(0.0, 0.0, 0.0, False, "no usable pixels", 0)


# --------------------------------------------------------------------------
# the measured traps
# --------------------------------------------------------------------------


def test_a_stationary_frame_boundary_does_not_capture_the_answer():
    """The regression for `turns/17/brief.md` §8.1.

    GEOMA pads every frame with exact zeros in a barrel shape, giving a
    100%-contrast boundary at identical coordinates in every frame. Raw phase
    correlation locks onto it and confidently reports zero motion -- measured on
    real frames, a peak of 0.068 at (0,0) against 0.033 for the true shift.
    Cropping does not fix it; tapering does.

    There is no global Hann window: the validity-mask taper is the *only* thing
    suppressing the boundary. The window is wide enough to hold both the zero
    shift the boundary pulls toward and the true one.
    """
    border = np.zeros((SIZE, SIZE), dtype=bool)
    border[40:-40, 40:-40] = True  # everything outside is "padding"

    a, b = _scene(), _scene((9, -6))
    a = np.where(border, a, 0.0).astype(np.float32)
    b = np.where(border, b, 0.0).astype(np.float32)
    valid = border.astype(np.float32)

    res = register.constrained_shift(_prep(a, valid), _prep(b, valid), 0.0, 0.0, 12.0)
    assert (-res.drow, -res.dcol) == pytest.approx((9, -6), abs=1.0)
    assert (abs(res.drow), abs(res.dcol)) != (0.0, 0.0), "locked onto the stationary border"


def test_missing_data_bands_do_not_move_the_answer():
    """`KI-25` / `KI-29` regions are masked out rather than correlated on."""
    a, b = _scene(), _scene((6, 5))
    a[80:130, :] = -400.0  # a dropout band, at different rows in each frame
    b[300:350, :] = -400.0
    res = register.constrained_shift(_prep(a), _prep(b), 0.0, 0.0, 12.0)
    assert (-res.drow, -res.dcol) == pytest.approx((6, 5), abs=1.5)


# --------------------------------------------------------------------------
# patch extraction
# --------------------------------------------------------------------------


def test_a_patch_hanging_off_the_frame_is_marked_invalid_there():
    a = np.ones((1000, 1000), dtype=np.float32)
    patch, valid = register.working_patch(a, 1.0, 10.0, 10.0, 200)
    assert patch.shape == (200, 200)
    assert (valid > 0.5).any(), "the overlapping part must survive"
    assert (valid < 0.5).sum() > 200 * 200 // 2, "most of this patch is off the frame"


def test_the_array_edge_is_tapered_even_when_the_frame_runs_past_it():
    """At zoom > 2 the array crops the source, so the crop boundary is a hard
    edge -- the same trap as GEOMA's padding. Dropping the global Hann window
    means `working_patch` has to mark that border invalid itself.
    """
    a = np.ones((1000, 1000), dtype=np.float32)
    _, valid = register.working_patch(a, 4.0, 500.0, 500.0, 256)
    assert valid[0, :].max() == 0.0 and valid[-1, :].max() == 0.0
    assert valid[:, 0].max() == 0.0 and valid[:, -1].max() == 0.0
    assert valid[128, 128] > 0.5, "the middle of a fully-covered patch must be valid"


def test_the_patch_is_placed_to_sub_pixel_precision():
    """BUG 3. Rounding the centre to a whole source pixel injected up to
    0.5 x zoom canvas px of noise per frame -- 2.8 px at zoom 5.6, against a
    sub-pixel fit that resolves ~0.4 px -- and the chain accumulated it as a
    random walk. Half-pixel steps must move the patch.
    """
    a = _big()
    base, _ = register.working_patch(a, 1.0, 500.0, 500.0, 512)
    for delta in (0.25, 0.5, 0.75):
        moved, _ = register.working_patch(a, 1.0, 500.0 + delta, 500.0, 512)
        assert not np.allclose(base, moved), f"a {delta} px move did not change the patch"


# --------------------------------------------------------------------------
# db.assert_schema (first written for the retired register stage)
# --------------------------------------------------------------------------


_COLUMNS = "product_id, drow, dcol, agreement"


def test_a_stale_table_shape_fails_immediately(tmp_path):
    """A renamed column must fail at startup, not after the sweep.

    The stage measures every frame before it writes any of them, so a schema
    mismatch that surfaces at the first INSERT costs the entire run -- which is
    exactly what happened when `consistency_px` became `agreement`.
    """
    import sqlite3

    from voyager_flyby import db

    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE t (product_id TEXT PRIMARY KEY, drow REAL, stale REAL)")
    with pytest.raises(RuntimeError, match="drop the table"):
        db.assert_schema(conn, "t", _COLUMNS)


def test_assert_schema_accepts_a_matching_table():
    import sqlite3

    from voyager_flyby import db

    conn = sqlite3.connect(":memory:")
    conn.execute(f"CREATE TABLE t ({', '.join(c + ' REAL' for c in _COLUMNS.split(', '))})")
    db.assert_schema(conn, "t", _COLUMNS)  # must not raise


def test_assert_schema_is_silent_when_the_table_does_not_exist():
    import sqlite3

    from voyager_flyby import db

    db.assert_schema(sqlite3.connect(":memory:"), "t", _COLUMNS)
