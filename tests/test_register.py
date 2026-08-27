"""Frame-to-frame registration (`KI-5`, future work item 4).

Synthetic frames with known answers -- no fixtures, no DB, no cached pickles.

The tests that carry the weight are the ones reproducing measured failures of
naive phase correlation (`turns/17/brief.md` §8): the frame boundary capturing
the answer, and peak strength lying about confidence.
"""

import numpy as np
import pytest

from voyager_flyby import config, register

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
    return np.ones(a.shape, dtype=bool)


def _prep(a):
    return register.prepare(a, _all_valid(a))


# --------------------------------------------------------------------------
# the measurement itself
# --------------------------------------------------------------------------


@pytest.mark.parametrize("shift", [(0, 0), (5, 0), (0, -7), (11, 6), (-9, -13)])
def test_a_known_shift_is_recovered(shift):
    dr, dc, _ = register.correlate(_prep(_scene()), _prep(_scene(shift)), 40)
    assert (-dr, -dc) == pytest.approx(shift, abs=0.6)


def test_the_sign_convention_is_what_the_stage_assumes():
    """`correlate(a, b)` returns the negative of b's content shift.

    Pinned as a test because the stage integrates pairwise residuals and a sign
    error there would produce a correction that doubles the jitter instead of
    removing it -- while still looking like a plausible number in the table.
    """
    dr, dc, _ = register.correlate(_prep(_scene()), _prep(_scene((7, -4))), 40)
    assert dr == pytest.approx(-7, abs=0.6)
    assert dc == pytest.approx(+4, abs=0.6)


def test_subpixel_refinement_returns_a_non_integer_answer():
    """The parabolic fit must actually refine rather than snap to the grid.

    A genuine sub-pixel shift is awkward to synthesise without resampling (which
    would itself blur and bias the answer), so this asserts the weaker property
    that matters: the estimator is capable of returning a fractional offset.
    """
    a = _scene()
    b = 0.5 * (_scene((4, 0)) + _scene((5, 0)))  # something between two integers
    dr, _, _ = register.correlate(_prep(a), _prep(b), 40)
    assert 3.5 < -dr < 5.5


# --------------------------------------------------------------------------
# the measured traps
# --------------------------------------------------------------------------


def test_a_stationary_frame_boundary_does_not_capture_the_answer():
    """The regression for `turns/17/brief.md` §8.1.

    GEOMA pads every frame with exact zeros in a barrel shape, giving a
    100%-contrast boundary at identical coordinates in every frame. Raw phase
    correlation locks onto it and confidently reports zero motion -- measured on
    real frames, a peak of 0.068 at (0,0) against 0.033 for the true shift.
    Cropping does not fix it; the Hann window in `prepare` does.
    """
    border = np.zeros((SIZE, SIZE), dtype=bool)
    border[40:-40, 40:-40] = True  # everything outside is "padding"

    a, b = _scene(), _scene((9, -6))
    a = np.where(border, a, 0.0).astype(np.float32)
    b = np.where(border, b, 0.0).astype(np.float32)

    dr, dc, _ = register.correlate(_prep(a), _prep(b), 40)
    assert (-dr, -dc) == pytest.approx((9, -6), abs=1.0)
    assert (abs(dr), abs(dc)) != (0.0, 0.0), "locked onto the stationary border"


def test_missing_data_bands_do_not_move_the_answer():
    """`KI-25` / `KI-29` regions are masked out rather than correlated on."""
    a, b = _scene(), _scene((6, 5))
    va, vb = _all_valid(a), _all_valid(b)
    a[80:130, :] = -400.0  # a dropout band, at different rows in each frame
    b[300:350, :] = -400.0
    dr, dc, _ = register.correlate(register.prepare(a, va), register.prepare(b, vb), 40)
    assert (-dr, -dc) == pytest.approx((6, 5), abs=1.5)


# --------------------------------------------------------------------------
# refusing
# --------------------------------------------------------------------------


def test_a_consistent_pair_is_accepted_and_reports_its_shift():
    res = register.measure_pair(_scene(), _scene((8, -5)), (200.0, 200.0), (200.0, 200.0), 60.0)
    assert res.ok
    assert (-res.drow, -res.dcol) == pytest.approx((8, -5), abs=1.0)
    assert res.agreement > config.REGISTER_MIN_AGREEMENT


def test_two_unrelated_frames_are_refused():
    """The gate is agreement at the claimed shift, and it has to be that.

    Peak strength lies -- 3.88 peak-to-next on a zero-lock that missed 137 px.
    Bidirectional consistency is worse than useless: the reversed phase
    correlation surface is the exact point reflection of the forward one, so the
    peaks always negate. These two pure-noise frames passed that check with a
    disagreement of exactly 0.0 before it was replaced.
    """
    rng = np.random.default_rng(9)
    a = rng.normal(0, 1, (SIZE, SIZE)).astype(np.float32)
    b = rng.normal(0, 1, (SIZE, SIZE)).astype(np.float32)
    res = register.measure_pair(a, b, (200.0, 200.0), (200.0, 200.0), 60.0)
    assert not res.ok
    assert res.agreement < config.REGISTER_MIN_AGREEMENT


def test_an_empty_patch_is_refused_rather_than_returning_zero():
    blank = np.full((SIZE, SIZE), -500.0, dtype=np.float32)  # all below the pedestal floor
    res = register.measure_pair(blank, _scene(), (200.0, 200.0), (200.0, 200.0), 60.0)
    assert not res.ok and res.reason == "no usable pixels"


def test_agreement_separates_a_real_match_from_an_accidental_peak():
    a, b = _scene(), _scene((6, -3))
    pa, pb = _prep(a), _prep(b)
    dr, dc, _ = register.correlate(pa, pb, 40)
    good = register.agreement(
        register.prepare(a, _all_valid(a), window=False),
        register.prepare(b, _all_valid(b), window=False),
        dr,
        dc,
    )
    wrong = register.agreement(
        register.prepare(a, _all_valid(a), window=False),
        register.prepare(b, _all_valid(b), window=False),
        dr + 25,
        dc - 25,
    )
    assert good > 0.5 and wrong < good


def test_a_shift_beyond_the_bound_is_refused():
    """Where the prior is trusted, a large demanded correction is a detector
    failure rather than a discovery."""
    big = int(config.REGISTER_MAX_RESIDUAL_PX) + 25
    res = register.measure_pair(
        _scene(), _scene((big, 0)), (200.0, 200.0), (200.0, 200.0), 60.0, max_shift=big + 20
    )
    assert not res.ok


# --------------------------------------------------------------------------
# patch extraction and the drift split
# --------------------------------------------------------------------------


def test_extract_patch_marks_everything_outside_the_frame_invalid():
    a = np.ones((1000, 1000), dtype=np.float32)
    patch, valid = register.extract_patch(a, 10.0, 10.0, 200)
    assert patch.shape == (200, 200)
    assert not valid.all() and valid.any()
    assert valid.sum() == 110 * 110  # the part that overlaps the frame


def test_patch_size_tracks_saturn_and_stays_within_its_bounds():
    small = register.patch_size_for(5.0)
    big = register.patch_size_for(5000.0)
    assert small == config.REGISTER_PATCH_MIN_PX
    assert big == config.REGISTER_PATCH_MAX_PX
    assert small < register.patch_size_for(120.0) < big


def test_smoothing_removes_drift_and_keeps_jitter():
    """The property that makes integration safe: a ramp is drift, not jitter.

    Chaining alone accumulates without bound -- the failure the previous attempt
    fought with the brightness centroid. Subtracting a running mean leaves the
    slow component with SPICE.
    """
    n = 300
    drift = np.linspace(0, 60, n)
    jitter = np.zeros(n)
    jitter[::2] = 3.0
    out = register.smooth_correction(drift + jitter, config.REGISTER_SMOOTH_FRAMES)

    assert abs(out.mean()) < 1.0, "the ramp should be gone"
    assert out.std() == pytest.approx(jitter.std(), abs=0.6), "the jitter should survive"


def test_smoothing_is_a_no_op_for_a_degenerate_window():
    v = np.array([1.0, 2.0, 3.0])
    assert np.array_equal(register.smooth_correction(v, 1), v)
    assert register.smooth_correction(np.array([]), 9).size == 0


# --------------------------------------------------------------------------
# the stage itself
# --------------------------------------------------------------------------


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
    from voyager_flyby.stages.ingest import SCHEMA as METADATA_SCHEMA
    from voyager_flyby.stages.ingest import pickle_path
    from voyager_flyby.stages.register import RegisterStage
    from voyager_flyby.stages.saturn_centered_scaled import SCHEMA as SCALED_SCHEMA
    from voyager_flyby.stages.spice import SCHEMA_GEOMETRY as SPICE_SCHEMA

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    db.ensure_pipeline_state(conn)
    for schema in (METADATA_SCHEMA, SPICE_SCHEMA, SCALED_SCHEMA):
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
            "VALUES (?, ?, 'NARROW ANGLE', 1)",
            (pid, f"1980-09-01 00:0{i}:00+00:00"),
        )
        conn.execute(
            "INSERT INTO spice_geometry (product_id, has_pointing, saturn_row, saturn_col, "
            "saturn_eq_radius_px, pole_pos_angle_deg) VALUES (?, 1, 500.0, 500.0, 60.0, 45.0)",
            (pid,),
        )
        conn.execute(
            "INSERT INTO saturn_centered_scaled (product_id, regime, centering) "
            "VALUES (?, 'A', 'saturn')",
            (pid,),
        )
    conn.commit()

    RegisterStage(images_dir=images).run(conn)

    rows = {r["product_id"]: r for r in conn.execute("SELECT * FROM register")}
    assert len(rows) == 3
    assert any(r["status"] == "applied" for r in rows.values())
    for r in rows.values():
        assert r["drow"] is not None and r["dcol"] is not None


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
    from voyager_flyby.stages.ingest import SCHEMA as METADATA_SCHEMA
    from voyager_flyby.stages.ingest import pickle_path
    from voyager_flyby.stages.register import RegisterStage
    from voyager_flyby.stages.saturn_centered_scaled import SCHEMA as SCALED_SCHEMA
    from voyager_flyby.stages.spice import SCHEMA_GEOMETRY as SPICE_SCHEMA

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    db.ensure_pipeline_state(conn)
    for schema in (METADATA_SCHEMA, SPICE_SCHEMA, SCALED_SCHEMA):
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
            "VALUES (?, ?, 'NARROW ANGLE', 1)",
            (pid, f"1980-09-01 00:0{i}:00+00:00"),
        )
        conn.execute(
            "INSERT INTO spice_geometry (product_id, has_pointing, saturn_row, saturn_col, "
            "saturn_eq_radius_px, pole_pos_angle_deg) VALUES (?, 1, 500.0, 500.0, 60.0, 45.0)",
            (pid,),
        )
        conn.execute(
            "INSERT INTO saturn_centered_scaled (product_id, regime, centering) "
            "VALUES (?, 'A', 'saturn')",
            (pid,),
        )
    conn.commit()

    stage = RegisterStage(images_dir=images)
    stage.run(conn)
    first = {r["product_id"]: r["pair_drow"] for r in conn.execute("SELECT * FROM register")}

    # Deleting the pickles means a second run *must* be skipping the measurement:
    # if it re-measured anything it would fail to open them.
    for f in images.iterdir():
        f.unlink()
    stage.run(conn)
    again = {r["product_id"]: r["pair_drow"] for r in conn.execute("SELECT * FROM register")}
    assert again == first
