"""Frame-to-frame registration (`KI-5`, future work item 4).

Synthetic frames with known answers -- no fixtures, no DB, no cached pickles.

The tests that carry the weight are the ones reproducing measured failures of
naive phase correlation (`turns/17/brief.md` §8): the frame boundary capturing
the answer, and peak strength lying about confidence.
"""

import datetime as dt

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


# --------------------------------------------------------------------------
# the measurement itself
# --------------------------------------------------------------------------


@pytest.mark.parametrize("shift", [(0, 0), (5, 0), (0, -7), (11, 6), (-9, -13)])
def test_a_known_shift_is_recovered(shift):
    res = register.select_shift(_prep(_scene()), _prep(_scene(shift)))
    assert (-res.drow, -res.dcol) == pytest.approx(shift, abs=0.6)


def test_the_sign_convention_is_what_the_stage_assumes():
    """`select_shift(a, b)` returns the negative of b's content shift.

    Pinned as a test because the stage integrates pairwise residuals and a sign
    error there would produce a correction that doubles the jitter instead of
    removing it -- while still looking like a plausible number in the table.
    """
    res = register.select_shift(_prep(_scene()), _prep(_scene((7, -4))))
    assert res.drow == pytest.approx(-7, abs=0.6)
    assert res.dcol == pytest.approx(+4, abs=0.6)


def test_subpixel_refinement_returns_a_non_integer_answer():
    """The parabolic fit must actually refine rather than snap to the grid.

    A genuine sub-pixel shift is awkward to synthesise without resampling (which
    would itself blur and bias the answer), so this asserts the weaker property
    that matters: the estimator is capable of returning a fractional offset.
    """
    a = _scene()
    b = 0.5 * (_scene((4, 0)) + _scene((5, 0)))  # something between two integers
    res = register.select_shift(_prep(a), _prep(b))
    assert 3.5 < -res.drow < 5.5


# --------------------------------------------------------------------------
# turn 19: the search is global and agreement chooses
# --------------------------------------------------------------------------


def test_the_selector_prefers_a_true_match_over_a_stronger_spurious_peak(monkeypatch):
    """The property the whole turn-19 design rests on.

    A feature identical in both frames -- here a grid, in the archive GEOMA's
    zero padding and the reseau residue -- produces a strong phase-correlation
    peak at zero shift, because *full* phase whitening weights a 5% periodic
    pattern as heavily as the subject. The global maximum is therefore wrong.
    Agreement, evaluated at each candidate, is what finds the right one.

    Pinned at `gamma=0.0` deliberately, monkeypatched in regardless of the
    pipeline's live default (0.25 as of KI-34's adoption, which softens this
    exact failure and would make the fixture's zero-lock premise stop holding)
    -- this test is about the selector's defence against full whitening's known
    failure mode, not about whatever gamma happens to be configured today.

    Without this test the selector could silently degrade into "take the global
    maximum" and every number in the table would still look plausible.

    The fixture puts the moving subject in the low frequencies (a band-limited
    texture, which carries nearly all the variance) and the stationary feature in
    the high ones (white noise, identical in both frames). Phase correlation
    normalises every frequency to unit magnitude, so the stationary component
    wins the vote and the surface peaks at zero; the plain correlation
    coefficient is dominated by the variance, so it prefers the truth.
    """
    from voyager_flyby import config

    monkeypatch.setattr(config, "REGISTER_WHITENING_GAMMA", 0.0)

    rng = np.random.default_rng(3)
    texture = register._boxblur(rng.normal(0, 1, (SIZE, SIZE)).astype(np.float32), 8) * 160.0
    stationary = rng.normal(0, 4.0, (SIZE, SIZE)).astype(np.float32)
    a = _prep((texture + stationary).astype(np.float32))
    b = _prep((np.roll(np.roll(texture, 9, 0), -6, 1) + stationary).astype(np.float32))

    peaks = register.candidate_peaks(
        register.correlation_surface(a, b),
        config.REGISTER_CANDIDATE_PEAKS,
        config.REGISTER_PEAK_SEPARATION_PX,
    )
    assert np.hypot(*peaks[0]) < 2.0, "fixture is not reproducing the zero-lock it exists for"

    res = register.select_shift(a, b)
    assert (-res.drow, -res.dcol) == pytest.approx((9, -6), abs=1.0)
    assert res.rank > 0, "the true shift was the global maximum, so nothing was selected"


def test_the_true_peak_is_not_blanked_by_a_nearby_spurious_one():
    """`REGISTER_PEAK_SEPARATION_PX` must stay small.

    Each accepted candidate blanks a box about itself, so a separation wider
    than the distance between the artifact and the truth deletes the answer.
    Turn 17's measured zero-lock had the two peaks 41 px apart, and the value
    this test guards was originally set to 48 -- which would have blanked it.
    """
    from voyager_flyby import config

    assert config.REGISTER_PEAK_SEPARATION_PX <= 16

    surface = np.zeros((256, 256), dtype=np.float32)
    surface[128, 128] = 1.0  # the artifact, at zero shift
    surface[138, 148] = 0.9  # the truth, 22 px away
    peaks = register.candidate_peaks(surface, 4, config.REGISTER_PEAK_SEPARATION_PX)
    assert any(abs(r - 10) < 2 and abs(c - 20) < 2 for r, c in peaks), (
        f"the true peak was blanked by the artifact; got {peaks}"
    )


def test_agreement_is_evaluated_at_the_shift_it_was_given():
    """The sign regression.

    Through turn 18 `agreement` rolled the wrong way, so every pair was scored at
    twice the wrong offset: 0.0023 at the true peak against 0.9972 at its
    negation. Small steps hid it -- a few pixels correlates nearly as well either
    way -- so what it actually did was reject the pairs with large real motion.
    """
    rng = np.random.default_rng(1)
    a = rng.normal(0, 1, (256, 256)).astype(np.float32)
    b = np.roll(np.roll(a, 40, axis=0), -25, axis=1)
    pa, pb = _prep(a), _prep(b)
    res = register.select_shift(pa, pb)
    assert res.agreement > 0.9
    assert register.agreement(pa, pb, -res.drow, -res.dcol) < 0.2


def test_a_large_shift_is_recovered_that_the_old_bound_could_not_express():
    """The bounded search reached +-160 canvas px. Real motion exceeds it.

    Measured on two real pairs, the bound was truncating shifts of 230 and 260
    canvas px that scored better than the answers it allowed.
    """
    n = 1024
    rng = np.random.default_rng(5)
    scene = rng.normal(0.0, 1.0, (n, n)).astype(np.float32)
    rr, cc = np.mgrid[0:n, 0:n]
    scene[np.hypot(rr - n // 2, cc - n // 2) < 90] += 20.0
    moved = np.roll(np.roll(scene, 300, axis=0), -200, axis=1)

    res = register.select_shift(_prep(scene), _prep(moved))
    assert (-res.drow, -res.dcol) == pytest.approx((300, -200), abs=2.0)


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

    Reuses the zero-lock fixture from
    `test_the_selector_prefers_a_true_match_over_a_stronger_spurious_peak`: at
    gamma=0 the stationary high-frequency artifact wins the vote (that is the
    whole point of the fixture). At gamma=1, amplitude is no longer discarded,
    so the band-limited, high-variance true motion should dominate instead --
    the failure this stage's `agreement`-based selector exists to route around
    should not need routing around at gamma=1 on this fixture.
    """
    rng = np.random.default_rng(3)
    texture = register._boxblur(rng.normal(0, 1, (SIZE, SIZE)).astype(np.float32), 8) * 160.0
    stationary = rng.normal(0, 4.0, (SIZE, SIZE)).astype(np.float32)
    a = _prep((texture + stationary).astype(np.float32))
    b = _prep((np.roll(np.roll(texture, 9, 0), -6, 1) + stationary).astype(np.float32))

    surface = register.correlation_surface(a, b, gamma=1.0)
    n0 = surface.shape[0] // 2
    r, c = np.unravel_index(np.argmax(surface), surface.shape)
    # The surface reports the negative of b's content shift (same convention
    # `select_shift`/`agreement` use elsewhere in this file), so a +9,-6 roll
    # of b's content peaks at -9,+6.
    assert (r - n0, c - n0) == (-9, 6)


# --------------------------------------------------------------------------
# constrained_shift -- human-seeded, radius-bounded search (turn 31)
# --------------------------------------------------------------------------


@pytest.mark.parametrize("shift", [(0, 0), (3, -2), (-5, 4)])
def test_constrained_shift_recovers_a_shift_inside_the_window(shift):
    """A seed close to the true shift, with a radius covering it, recovers it --
    same tolerance as `select_shift`'s own known-shift tests."""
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
    shift, not some placeholder -- same discipline as `select_shift`."""
    res = register.constrained_shift(_prep(_scene()), _prep(_scene((2, -1))), -2.0, 1.0, 6.0)
    assert res.agreement > 0.5
    assert res.ok


def test_constrained_shift_handles_empty_patches():
    empty = np.zeros((32, 32), dtype=np.float32)
    res = register.constrained_shift(empty, empty, 0.0, 0.0, 6.0)
    assert res == register.PairShift(0.0, 0.0, 0.0, False, "no usable pixels", 0)


# --------------------------------------------------------------------------
# the CoG-proximity prior (turn 21, KI-35)
# --------------------------------------------------------------------------


def test_select_shift_anchor_is_a_soft_nudge_not_an_override(monkeypatch):
    """A decisively better real match must still win, however far the anchor is.

    Turn 19's lesson applied to the new prior: a positional preference must
    never be strong enough to override a clearly-better real match -- the same
    failure a hard search-radius bound caused before it was removed. Mocks
    `candidate_peaks`/`agreement` directly so the ranking arithmetic is tested
    in isolation from real image correlation.
    """
    from voyager_flyby import config

    monkeypatch.setattr(config, "REGISTER_AGREEMENT_DOWNSAMPLE", 1)
    peaks = [(0.0, 0.0), (50.0, 50.0)]
    scores = {(0.0, 0.0): 0.3, (50.0, 50.0): 0.9}
    monkeypatch.setattr(register, "candidate_peaks", lambda *a, **k: peaks)
    monkeypatch.setattr(register, "agreement", lambda a, b, dr, dc: scores[(round(dr), round(dc))])

    a = b = np.ones((8, 8), dtype=np.float32)
    # anchor sits exactly at the near, worse-agreement candidate
    res = register.select_shift(a, b, anchor=(0.0, 0.0))
    assert (res.drow, res.dcol) == (50.0, 50.0)


def test_select_shift_anchor_breaks_a_near_tie_and_leaves_agreement_pure(monkeypatch):
    """Near a tie, the anchor should decide it -- and the *reported* agreement
    must stay the unbiased real-pixel value at the winning shift, never mixed
    with the prior term (it is also `REGISTER_MIN_AGREEMENT`'s confidence
    measure and must mean what it says).
    """
    from voyager_flyby import config

    monkeypatch.setattr(config, "REGISTER_AGREEMENT_DOWNSAMPLE", 1)
    peaks = [(0.0, 0.0), (600.0, 0.0)]
    scores = {(0.0, 0.0): 0.80, (600.0, 0.0): 0.82}  # far one slightly better, unaided
    monkeypatch.setattr(register, "candidate_peaks", lambda *a, **k: peaks)
    monkeypatch.setattr(register, "agreement", lambda a, b, dr, dc: scores[(round(dr), round(dc))])

    a = b = np.ones((8, 8), dtype=np.float32)

    # without an anchor, the far-but-slightly-better candidate wins on raw agreement
    no_anchor = register.select_shift(a, b)
    assert (no_anchor.drow, no_anchor.dcol) == (600.0, 0.0)

    # with the anchor at the near candidate, the prior flips it
    with_anchor = register.select_shift(a, b, anchor=(0.0, 0.0))
    assert (with_anchor.drow, with_anchor.dcol) == (0.0, 0.0)
    assert with_anchor.agreement == scores[(0.0, 0.0)], (
        "the reported agreement must be the pure value, not agreement + prior"
    )


def test_select_shift_anchor_none_reproduces_pre_turn_21_behaviour():
    """`anchor=None` (the default) must change nothing -- every pre-existing
    `select_shift` test calls it with no anchor and must keep passing."""
    rng = np.random.default_rng(7)
    a = rng.normal(0, 1, (256, 256)).astype(np.float32)
    b = np.roll(np.roll(a, 12, axis=0), -8, axis=1)
    pa, pb = _prep(a), _prep(b)
    with_no_anchor = register.select_shift(pa, pb)
    explicit_none = register.select_shift(pa, pb, anchor=None)
    assert with_no_anchor == explicit_none


def test_measure_chain_step_converts_anchor_to_work_px(monkeypatch):
    """The anchor arrives in canvas px (like every other quantity in this
    module) and must be divided by `REGISTER_CANVAS_PER_WORK_PX` before
    reaching `select_shift`, which works purely in the array's own (work-px)
    coordinates -- a unit mistake here would be silent (per=1.0 in production
    hides it) rather than caught at the boundary.
    """
    from voyager_flyby import config

    captured = {}

    def fake_select_shift(a, b, anchor=None):
        captured["anchor"] = anchor
        return register.PairShift(0.0, 0.0, 1.0, True, "", 0)

    monkeypatch.setattr(config, "REGISTER_CANVAS_PER_WORK_PX", 2.0)
    monkeypatch.setattr(register, "select_shift", fake_select_shift)

    scene = _scene()
    register.measure_chain_step(
        scene, scene, 1.0, 1.0, (SIZE / 2, SIZE / 2), (SIZE / 2, SIZE / 2), anchor=(100.0, 50.0)
    )
    assert captured["anchor"] == (50.0, 25.0)


def test_measure_chain_step_anchor_none_by_default(monkeypatch):
    """Callers that don't know about the prior (or explicitly want it off)
    must not need to pass anything."""
    captured = {}

    def fake_select_shift(a, b, anchor=None):
        captured["anchor"] = anchor
        return register.PairShift(0.0, 0.0, 1.0, True, "", 0)

    monkeypatch.setattr(register, "select_shift", fake_select_shift)
    scene = _scene()
    register.measure_chain_step(scene, scene, 1.0, 1.0, (SIZE / 2, SIZE / 2), (SIZE / 2, SIZE / 2))
    assert captured["anchor"] is None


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

    This test carries more weight since turn 19 dropped the global Hann window:
    the validity-mask taper is now the *only* thing suppressing the boundary.
    """
    border = np.zeros((SIZE, SIZE), dtype=bool)
    border[40:-40, 40:-40] = True  # everything outside is "padding"

    a, b = _scene(), _scene((9, -6))
    a = np.where(border, a, 0.0).astype(np.float32)
    b = np.where(border, b, 0.0).astype(np.float32)
    valid = border.astype(np.float32)

    res = register.select_shift(_prep(a, valid), _prep(b, valid))
    assert (-res.drow, -res.dcol) == pytest.approx((9, -6), abs=1.0)
    assert (abs(res.drow), abs(res.dcol)) != (0.0, 0.0), "locked onto the stationary border"


def test_missing_data_bands_do_not_move_the_answer():
    """`KI-25` / `KI-29` regions are masked out rather than correlated on."""
    a, b = _scene(), _scene((6, 5))
    a[80:130, :] = -400.0  # a dropout band, at different rows in each frame
    b[300:350, :] = -400.0
    res = register.select_shift(_prep(a), _prep(b))
    assert (-res.drow, -res.dcol) == pytest.approx((6, 5), abs=1.5)


# --------------------------------------------------------------------------
# refusing
# --------------------------------------------------------------------------


def test_agreement_separates_a_real_match_from_an_accidental_peak():
    pa, pb = _prep(_scene()), _prep(_scene((6, -3)))
    res = register.select_shift(pa, pb)
    good = register.agreement(pa, pb, res.drow, res.dcol)
    wrong = register.agreement(pa, pb, res.drow + 25, res.dcol - 25)
    assert good > 0.5 and wrong < good


def test_two_unrelated_frames_are_reported_as_matching_nothing():
    """The last resort, and the only refusal left after turn 19.

    Applying a shift measured between frames with no relationship would put a
    several-hundred-pixel lurch in the film. `ok` is what the stage tests to
    carry its offset instead.
    """
    rng = np.random.default_rng(99)
    a = _prep(rng.normal(0, 1, (SIZE, SIZE)).astype(np.float32))
    b = _prep(rng.normal(0, 1, (SIZE, SIZE)).astype(np.float32))
    assert not register.select_shift(a, b).ok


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


def test_the_stage_runs_end_to_end(tmp_path):
    """A smoke test that actually calls `run()`.

    It exists because the stage shipped with `res.consistency_px` after that
    field had been renamed to `agreement`, and nothing caught it: ruff cannot
    see attribute access on a NamedTuple, and no test called the function. That
    is `KI-10`'s second instance, repeated. Any test that executes the stage
    against a couple of frames would have found it.
    """
    import pickle
    import sqlite3

    from voyager_flyby import db
    from voyager_flyby.stages.cog import SCHEMA as COG_SCHEMA
    from voyager_flyby.stages.ingest import SCHEMA as METADATA_SCHEMA
    from voyager_flyby.stages.ingest import pickle_path
    from voyager_flyby.stages.normalize import SCHEMA as NORM_SCHEMA
    from voyager_flyby.stages.register import RegisterStage
    from voyager_flyby.stages.saturn_centered_scaled import SCHEMA as SCALED_SCHEMA
    from voyager_flyby.stages.spice import SCHEMA_GEOMETRY as SPICE_SCHEMA

    # PARSE_DECLTYPES so TIMESTAMP columns come back as datetimes, as
    # `db.connect` does -- frame selection (`placement`) compares them to the dwell
    # window and a string would raise.
    conn = sqlite3.connect(":memory:", detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    db.ensure_pipeline_state(conn)
    for schema in (METADATA_SCHEMA, SPICE_SCHEMA, SCALED_SCHEMA, COG_SCHEMA, NORM_SCHEMA):
        conn.executescript(schema)

    images = tmp_path / "images"
    images.mkdir()
    for i, shift in enumerate([(0, 0), (4, -3), (-2, 5)]):
        pid = f"REG{i:05d}_GEOMED"
        big = np.zeros((1000, 1000), dtype=np.float32)
        big[300:700, 300:700] = _scene(shift)
        with open(pickle_path(images, pid), "wb") as f:
            pickle.dump(big, f, protocol=5)
        conn.execute(
            "INSERT INTO image_metadata (product_id, image_time, instrument_name, is_used) "
            "VALUES (?, ?, 'IMAGING SCIENCE SUBSYSTEM - NARROW ANGLE', 1)",
            (pid, dt.datetime(1980, 9, 1, 0, i, tzinfo=dt.UTC)),
        )
        conn.execute(
            "INSERT INTO spice_geometry (product_id, has_pointing, saturn_row, saturn_col, "
            "saturn_eq_radius_px, pole_pos_angle_deg) VALUES (?, 1, 500.0, 500.0, 60.0, 45.0)",
            (pid,),
        )
        conn.execute(
            "INSERT INTO saturn_centered_scaled (product_id, regime, centering, zoom, "
            "center_row, center_col) VALUES (?, 'A', 'saturn', 1.0, 500.0, 500.0)",
            (pid,),
        )
        conn.execute("INSERT INTO histogram_norm VALUES (?, 0.0, 100.0)", (pid,))
        conn.execute(
            "INSERT INTO image_cog (product_id, cog_row, cog_col) VALUES (?, 500.0, 500.0)",
            (pid,),
        )
    conn.commit()

    RegisterStage(images_dir=images).run(conn)

    rows = {r["product_id"]: r for r in conn.execute("SELECT * FROM register")}
    assert len(rows) == 3
    assert sum(r["status"] == "chained" for r in rows.values()) == 2
    assert sum(r["status"] == "seeded" for r in rows.values()) == 1
    assert len({r["chain_id"] for r in rows.values()}) == 1, "one unbroken chain"
    for r in rows.values():
        assert r["drow"] is not None and r["dcol"] is not None


def test_the_stage_clamps_a_large_offset(tmp_path, monkeypatch):
    """KI-32/KI-35: the offset is radially clamped after the chain step and
    the drag, direction preserved.

    Uses a real, moderate measured shift (~50 canvas px) and a tiny
    `REGISTER_MAX_OFFSET_PX` so the clamp is exercised without needing to
    engineer an implausibly large correlator answer through the fixture.
    """
    import pickle
    import sqlite3

    from voyager_flyby import config, db
    from voyager_flyby.stages.cog import SCHEMA as COG_SCHEMA
    from voyager_flyby.stages.ingest import SCHEMA as METADATA_SCHEMA
    from voyager_flyby.stages.ingest import pickle_path
    from voyager_flyby.stages.normalize import SCHEMA as NORM_SCHEMA
    from voyager_flyby.stages.register import RegisterStage
    from voyager_flyby.stages.saturn_centered_scaled import SCHEMA as SCALED_SCHEMA
    from voyager_flyby.stages.spice import SCHEMA_GEOMETRY as SPICE_SCHEMA

    monkeypatch.setattr(config, "REGISTER_MAX_OFFSET_PX", 2.0)

    conn = sqlite3.connect(":memory:", detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    db.ensure_pipeline_state(conn)
    for schema in (METADATA_SCHEMA, SPICE_SCHEMA, SCALED_SCHEMA, COG_SCHEMA, NORM_SCHEMA):
        conn.executescript(schema)

    images = tmp_path / "images"
    images.mkdir()
    for i, shift in enumerate([(0, 0), (40, -30)]):
        pid = f"CLAMP{i:05d}_GEOMED"
        big = np.zeros((1000, 1000), dtype=np.float32)
        big[300:700, 300:700] = _scene(shift)
        with open(pickle_path(images, pid), "wb") as f:
            pickle.dump(big, f, protocol=5)
        conn.execute(
            "INSERT INTO image_metadata (product_id, image_time, instrument_name, is_used) "
            "VALUES (?, ?, 'IMAGING SCIENCE SUBSYSTEM - NARROW ANGLE', 1)",
            (pid, dt.datetime(1980, 9, 1, 0, i, tzinfo=dt.UTC)),
        )
        conn.execute(
            "INSERT INTO spice_geometry (product_id, has_pointing, saturn_row, saturn_col, "
            "saturn_eq_radius_px, pole_pos_angle_deg) VALUES (?, 1, 500.0, 500.0, 60.0, 45.0)",
            (pid,),
        )
        conn.execute(
            "INSERT INTO saturn_centered_scaled (product_id, regime, centering, zoom, "
            "center_row, center_col) VALUES (?, 'A', 'saturn', 1.0, 500.0, 500.0)",
            (pid,),
        )
        conn.execute("INSERT INTO histogram_norm VALUES (?, 0.0, 100.0)", (pid,))
        conn.execute(
            "INSERT INTO image_cog (product_id, cog_row, cog_col) VALUES (?, 500.0, 500.0)",
            (pid,),
        )
    conn.commit()

    RegisterStage(images_dir=images).run(conn)

    rows = {r["product_id"]: r for r in conn.execute("SELECT * FROM register")}
    chained = rows["CLAMP00001_GEOMED"]
    assert chained["status"] == "chained"
    assert chained["shift_drow"] is not None, "fixture must actually measure a real shift"
    unclamped_mag = (chained["shift_drow"] ** 2 + chained["shift_dcol"] ** 2) ** 0.5
    assert unclamped_mag > config.REGISTER_MAX_OFFSET_PX, (
        "fixture's real shift must exceed the clamp for this test to mean anything"
    )

    stored = np.array([chained["canvas_drow"], chained["canvas_dcol"]])
    stored_mag = float(np.hypot(*stored))
    assert stored_mag == pytest.approx(config.REGISTER_MAX_OFFSET_PX, abs=1e-6)

    # Direction preserved: reproduce the exact pre-clamp vector (offset started
    # at (0,0) on the seed frame, minus the measured shift, then dragged
    # toward target=(0,0) since cog==centre in this fixture) and check the
    # stored, clamped vector is a positive scalar multiple of it -- colinear
    # (cross product ~0) and not flipped (dot product > 0).
    alpha = register.drag_alpha(config.REGISTER_DRAG_HALFLIFE_S, config.EXPORT_FRAMERATE)
    pre_clamp = np.array([-chained["shift_drow"], -chained["shift_dcol"]])
    pre_clamp = pre_clamp + alpha * (np.array([0.0, 0.0]) - pre_clamp)

    cross = pre_clamp[0] * stored[1] - pre_clamp[1] * stored[0]
    dot = pre_clamp[0] * stored[0] + pre_clamp[1] * stored[1]
    assert abs(cross) < 1e-3 * float(np.hypot(*pre_clamp)) * stored_mag
    assert dot > 0


def test_a_stale_table_shape_fails_immediately(tmp_path):
    """A renamed column must fail at startup, not after the sweep.

    The stage measures every frame before it writes any of them, so a schema
    mismatch that surfaces at the first INSERT costs the entire run -- which is
    exactly what happened when `consistency_px` became `agreement`.
    """
    import sqlite3

    from voyager_flyby import db
    from voyager_flyby.stages.register import COLUMNS

    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE register (product_id TEXT PRIMARY KEY, drow REAL, stale REAL)")
    with pytest.raises(RuntimeError, match="drop the table"):
        db.assert_schema(conn, "register", COLUMNS)


def test_assert_schema_accepts_a_matching_table():
    import sqlite3

    from voyager_flyby import db
    from voyager_flyby.stages.register import COLUMNS, SCHEMA

    conn = sqlite3.connect(":memory:")
    conn.execute(SCHEMA)
    db.assert_schema(conn, "register", COLUMNS)  # must not raise


def test_assert_schema_is_silent_when_the_table_does_not_exist():
    import sqlite3

    from voyager_flyby import db
    from voyager_flyby.stages.register import COLUMNS

    db.assert_schema(sqlite3.connect(":memory:"), "register", COLUMNS)


def test_the_stage_is_resumable(tmp_path):
    """Phase 1 must skip pairs it has already measured.

    The stage originally held everything in memory and wrote at the end, so a
    run killed part-way lost all of it -- which happened twice, at ten minutes a
    time, and violates the architecture's rule that every stage is resumable.
    """
    import pickle
    import sqlite3

    from voyager_flyby import db
    from voyager_flyby.stages.cog import SCHEMA as COG_SCHEMA
    from voyager_flyby.stages.ingest import SCHEMA as METADATA_SCHEMA
    from voyager_flyby.stages.ingest import pickle_path
    from voyager_flyby.stages.normalize import SCHEMA as NORM_SCHEMA
    from voyager_flyby.stages.register import RegisterStage
    from voyager_flyby.stages.saturn_centered_scaled import SCHEMA as SCALED_SCHEMA
    from voyager_flyby.stages.spice import SCHEMA_GEOMETRY as SPICE_SCHEMA

    # PARSE_DECLTYPES so TIMESTAMP columns come back as datetimes, as
    # `db.connect` does -- frame selection (`placement`) compares them to the dwell
    # window and a string would raise.
    conn = sqlite3.connect(":memory:", detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    db.ensure_pipeline_state(conn)
    for schema in (METADATA_SCHEMA, SPICE_SCHEMA, SCALED_SCHEMA, COG_SCHEMA, NORM_SCHEMA):
        conn.executescript(schema)
    images = tmp_path / "images"
    images.mkdir()
    for i, shift in enumerate([(0, 0), (4, -3), (-2, 5)]):
        pid = f"RES{i:05d}_GEOMED"
        big = np.zeros((1000, 1000), dtype=np.float32)
        big[300:700, 300:700] = _scene(shift)
        with open(pickle_path(images, pid), "wb") as f:
            pickle.dump(big, f, protocol=5)
        conn.execute(
            "INSERT INTO image_metadata (product_id, image_time, instrument_name, is_used) "
            "VALUES (?, ?, 'IMAGING SCIENCE SUBSYSTEM - NARROW ANGLE', 1)",
            (pid, dt.datetime(1980, 9, 1, 0, i, tzinfo=dt.UTC)),
        )
        conn.execute(
            "INSERT INTO spice_geometry (product_id, has_pointing, saturn_row, saturn_col, "
            "saturn_eq_radius_px, pole_pos_angle_deg) VALUES (?, 1, 500.0, 500.0, 60.0, 45.0)",
            (pid,),
        )
        conn.execute(
            "INSERT INTO saturn_centered_scaled (product_id, regime, centering, zoom, "
            "center_row, center_col) VALUES (?, 'A', 'saturn', 1.0, 500.0, 500.0)",
            (pid,),
        )
        conn.execute("INSERT INTO histogram_norm VALUES (?, 0.0, 100.0)", (pid,))
        conn.execute(
            "INSERT INTO image_cog (product_id, cog_row, cog_col) VALUES (?, 500.0, 500.0)",
            (pid,),
        )
    conn.commit()

    stage = RegisterStage(images_dir=images)
    stage.run(conn)
    first = {r["product_id"]: r["canvas_drow"] for r in conn.execute("SELECT * FROM register")}

    # Deleting the pickles means a second run *must* be skipping the measurement:
    # if it re-measured anything it would fail to open them.
    for f in images.iterdir():
        f.unlink()
    stage.run(conn)
    again = {r["product_id"]: r["canvas_drow"] for r in conn.execute("SELECT * FROM register")}
    assert again == first


def test_the_stage_resumes_from_pipeline_state_and_recomputes_to_the_end(tmp_path):
    """Turn 35: `register` keeps `pipeline_state` rows like every stage, so a
    dirtied middle frame is where it resumes -- and, because the chain carries
    state forward, every later frame is recomputed too, done or not. Nothing
    before it is touched. Each row records the base geometry it consumed.
    """
    import pickle
    import sqlite3

    from voyager_flyby import db
    from voyager_flyby.stages.cog import SCHEMA as COG_SCHEMA
    from voyager_flyby.stages.ingest import SCHEMA as METADATA_SCHEMA
    from voyager_flyby.stages.ingest import pickle_path
    from voyager_flyby.stages.normalize import SCHEMA as NORM_SCHEMA
    from voyager_flyby.stages.register import RegisterStage
    from voyager_flyby.stages.saturn_centered_scaled import SCHEMA as SCALED_SCHEMA
    from voyager_flyby.stages.spice import SCHEMA_GEOMETRY as SPICE_SCHEMA

    conn = sqlite3.connect(":memory:", detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    db.ensure_pipeline_state(conn)
    for schema in (METADATA_SCHEMA, SPICE_SCHEMA, SCALED_SCHEMA, COG_SCHEMA, NORM_SCHEMA):
        conn.executescript(schema)
    images = tmp_path / "images"
    images.mkdir()
    pids = [f"MID{i:05d}_GEOMED" for i in range(4)]
    for i, (pid, shift) in enumerate(zip(pids, [(0, 0), (4, -3), (-2, 5), (3, 3)], strict=True)):
        big = np.zeros((1000, 1000), dtype=np.float32)
        big[300:700, 300:700] = _scene(shift)
        with open(pickle_path(images, pid), "wb") as f:
            pickle.dump(big, f, protocol=5)
        conn.execute(
            "INSERT INTO image_metadata (product_id, image_time, instrument_name, is_used) "
            "VALUES (?, ?, 'IMAGING SCIENCE SUBSYSTEM - NARROW ANGLE', 1)",
            (pid, dt.datetime(1980, 9, 1, 0, i, tzinfo=dt.UTC)),
        )
        conn.execute(
            "INSERT INTO spice_geometry (product_id, has_pointing, saturn_row, saturn_col, "
            "saturn_eq_radius_px, pole_pos_angle_deg) VALUES (?, 1, 500.0, 500.0, 60.0, 45.0)",
            (pid,),
        )
        conn.execute(
            "INSERT INTO saturn_centered_scaled (product_id, regime, centering, zoom, "
            "center_row, center_col) VALUES (?, 'A', 'saturn', 1.0, 500.0, ?)",
            (pid, 500.0 + i),
        )
        conn.execute("INSERT INTO histogram_norm VALUES (?, 0.0, 100.0)", (pid,))
        conn.execute(
            "INSERT INTO image_cog (product_id, cog_row, cog_col) VALUES (?, 500.0, 500.0)",
            (pid,),
        )
    conn.commit()

    stage = RegisterStage(images_dir=images)
    stage.run(conn)
    assert db.done_ids(conn, "register") == set(pids)
    first = {r["product_id"]: dict(r) for r in conn.execute("SELECT * FROM register")}
    for i, pid in enumerate(pids):  # the stamps: the base it was measured against
        assert first[pid]["zoom_used"] == 1.0
        assert first[pid]["in_base_center_row"] == 500.0
        assert first[pid]["in_base_center_col"] == 500.0 + i
    assert stage.pending(conn) == set()

    # Dirty frame 2 only, and mark every row so a rewrite is visible.
    db.clear_state(conn, "register", pids[2])
    conn.execute("UPDATE register SET work_px = -1")
    conn.commit()
    assert stage.pending(conn) == {pids[2]}
    # Frame 0's pickle is gone: re-measuring frame 1 (which needs it) would fail.
    pickle_path(images, pids[0]).unlink()

    stage.run(conn)
    after = {r["product_id"]: dict(r) for r in conn.execute("SELECT * FROM register")}
    assert after[pids[0]]["work_px"] == -1 and after[pids[1]]["work_px"] == -1, "redone before"
    for pid in pids[2:]:  # recomputed, frame 3 included although it was still "done"
        assert after[pid]["work_px"] != -1
        for k in ("canvas_drow", "canvas_dcol", "status", "chain_id"):
            assert after[pid][k] == first[pid][k], (pid, k)
    assert db.done_ids(conn, "register") == set(pids)


# --------------------------------------------------------------------------
# turn 18: output-scale correlation, brightness-proofing, and the drag
# --------------------------------------------------------------------------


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


def test_a_shift_is_recovered_at_output_scale_in_canvas_pixels():
    """The measurement comes back in canvas px, not source px.

    Turn 17 measured in source px and bounded them there, so a 3 px correction
    became 17 canvas px at zoom 5.6 and the wide-angle regime got worse.
    """
    zoom = 2.0
    res = register.measure_chain_step(
        _big(), _big((6, -4)), zoom, zoom, (500.0, 500.0), (500.0, 500.0)
    )
    assert res.ok
    assert (-res.drow / zoom, -res.dcol / zoom) == pytest.approx((6, -4), abs=2.0)


def test_the_camera_change_is_not_a_break():
    """A 7.5x plate-scale step is comparable once both sides are at output scale.

    This is the property that lets the chain run straight through the NA->WA cut
    instead of resetting there. The two frames are the same scene at 7.5x
    different source scales, each with the zoom that the scale schedule would
    give it.
    """
    from PIL import Image as PILImage

    fine = _big()
    small = np.zeros((1000, 1000), dtype=np.float32)
    shrunk = np.asarray(
        PILImage.fromarray(fine, mode="F").resize((133, 133), PILImage.Resampling.BILINEAR),
        dtype=np.float32,
    )
    small[434:567, 434:567] = shrunk  # same scene, 7.5x smaller, still centred

    res = register.measure_chain_step(fine, small, 1.0, 7.5, (500.0, 500.0), (500.0, 500.0))
    assert res.agreement > 0.3, f"agreement {res.agreement:.2f} across the camera change"
    assert np.hypot(res.drow, res.dcol) < 40, "the scene did not move, so neither should the answer"


@pytest.mark.parametrize(
    ("scale", "pedestal"),
    [(1.0, 0.0), (3.0, 0.0), (1.0, -200.0), (0.25, 500.0)],
    ids=["as-is", "x3-brighter", "negative-pedestal", "dim-and-offset"],
)
def test_the_correlation_is_brightness_proof(scale, pedestal):
    """The peak must land where the images line up, whatever the brightness map.

    This is the user's stated requirement for turn 18 and the property that
    keeps registration independent of turn 16 and of future work item 5: those
    change how a frame is *shown*, not what this measures.
    """
    res = register.measure_chain_step(
        _big(),
        _big((5, 7), scale=scale, pedestal=pedestal),
        1.0,
        1.0,
        (500.0, 500.0),
        (500.0, 500.0),
    )
    assert res.ok
    assert (-res.drow, -res.dcol) == pytest.approx((5, 7), abs=3.0)


def test_the_frame_boundary_does_not_capture_the_answer_at_working_scale():
    """The measured trap, at the scale the stage actually runs.

    At zoom < 1 the source frame is smaller than the working patch, so GEOMA's
    zero padding sits *inside* it -- where a plain Hann window over the patch
    edge would not reach. `prepare_working` tapers by the validity mask instead.
    """
    res = register.measure_chain_step(
        _big(), _big((7, 5)), 0.7, 0.7, (500.0, 500.0), (500.0, 500.0)
    )
    assert res.ok
    assert np.hypot(res.drow, res.dcol) > 1.0, "locked onto the stationary frame boundary"


def test_drag_alpha_has_the_requested_half_life():
    """Applied repeatedly, the drag must halve the distance in the configured time."""
    fps, half = 30.0, 1.0
    alpha = register.drag_alpha(half, fps)
    x = 100.0
    for _ in range(int(half * fps)):
        x += alpha * (0.0 - x)
    assert x == pytest.approx(50.0, rel=0.02)


def test_drag_alpha_is_slower_for_a_longer_half_life():
    assert register.drag_alpha(4.0, 30.0) < register.drag_alpha(1.0, 30.0)


# --------------------------------------------------------------------------
# regressions for the three bugs found by review after the first turn-18 render
# --------------------------------------------------------------------------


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


def test_a_sub_pixel_shift_is_measured_not_rounded_away():
    """The whole point of BUG 3's fix: a fractional displacement must register."""
    a = _big()
    whole = register.measure_chain_step(a, a, 1.0, 1.0, (500.0, 500.0), (506.0, 500.0))
    half = register.measure_chain_step(a, a, 1.0, 1.0, (500.0, 500.0), (506.5, 500.0))
    assert abs(half.drow - whole.drow) > 0.1, "half a source pixel vanished"


def test_the_stage_reads_the_raw_centre_not_its_own_output(tmp_path):
    """BUG 1. The film's geometry is `base + register`, so a stage that took its
    centre from there would add its offset on top of itself on any re-run over
    a populated table. `frames()` must use the base layer alone
    (`FrameSequence` composed `upto="base"`).
    """
    import pickle
    import sqlite3

    from voyager_flyby import db
    from voyager_flyby.stages.cog import SCHEMA as COG_SCHEMA
    from voyager_flyby.stages.ingest import SCHEMA as METADATA_SCHEMA
    from voyager_flyby.stages.ingest import pickle_path
    from voyager_flyby.stages.normalize import SCHEMA as NORM_SCHEMA
    from voyager_flyby.stages.register import SCHEMA as REG_SCHEMA
    from voyager_flyby.stages.register import RegisterStage
    from voyager_flyby.stages.saturn_centered_scaled import SCHEMA as SCALED_SCHEMA
    from voyager_flyby.stages.spice import SCHEMA_GEOMETRY as SPICE_SCHEMA

    conn = sqlite3.connect(":memory:", detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    db.ensure_pipeline_state(conn)
    for schema in (
        METADATA_SCHEMA,
        SPICE_SCHEMA,
        SCALED_SCHEMA,
        COG_SCHEMA,
        NORM_SCHEMA,
        REG_SCHEMA,
    ):
        conn.executescript(schema)

    images = tmp_path / "images"
    images.mkdir()
    pid = "FEED00000_GEOMED"
    with open(pickle_path(images, pid), "wb") as f:
        pickle.dump(_big(), f, protocol=5)
    conn.execute(
        "INSERT INTO image_metadata (product_id, image_time, instrument_name, is_used) "
        "VALUES (?, ?, 'IMAGING SCIENCE SUBSYSTEM - NARROW ANGLE', 1)",
        (pid, dt.datetime(1980, 9, 1, tzinfo=dt.UTC)),
    )
    conn.execute(
        "INSERT INTO spice_geometry (product_id, has_pointing, saturn_row, saturn_col, "
        "saturn_eq_radius_px, pole_pos_angle_deg) VALUES (?, 1, 500.0, 500.0, 60.0, 45.0)",
        (pid,),
    )
    conn.execute(
        "INSERT INTO saturn_centered_scaled (product_id, regime, centering, zoom, "
        "center_row, center_col) VALUES (?, 'A', 'saturn', 1.0, 500.0, 500.0)",
        (pid,),
    )
    conn.execute("INSERT INTO histogram_norm VALUES (?, 0.0, 100.0)", (pid,))
    conn.execute(
        "INSERT INTO image_cog (product_id, cog_row, cog_col) VALUES (?, 500.0, 500.0)", (pid,)
    )
    # a pre-existing correction, as a resumed or re-run stage would find
    conn.execute(
        "INSERT INTO register (product_id, drow, dcol, canvas_drow, canvas_dcol, status) "
        "VALUES (?, 40.0, 40.0, 40.0, 40.0, 'chained')",
        (pid,),
    )
    conn.commit()

    row = RegisterStage(images_dir=images).frames(conn)[0]
    assert row["center_row"] == 500.0, (
        f"got {row['center_row']}, so the stage is reading its own output back "
        "through a geometry composed past the base layer"
    )
