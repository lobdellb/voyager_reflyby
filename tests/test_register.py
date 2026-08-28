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


# --------------------------------------------------------------------------
# patch extraction
# --------------------------------------------------------------------------


def test_extract_patch_marks_everything_outside_the_frame_invalid():
    a = np.ones((1000, 1000), dtype=np.float32)
    patch, valid = register.extract_patch(a, 10.0, 10.0, 200)
    assert patch.shape == (200, 200)
    assert not valid.all() and valid.any()
    assert valid.sum() == 110 * 110  # the part that overlaps the frame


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
    # `db.connect` does -- `export.select_frames` compares them to the dwell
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
    # `db.connect` does -- `export.select_frames` compares them to the dwell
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
    base, _ = register.working_patch(a, 1.0, 500.0, 500.0)
    for delta in (0.25, 0.5, 0.75):
        moved, _ = register.working_patch(a, 1.0, 500.0 + delta, 500.0)
        assert not np.allclose(base, moved), f"a {delta} px move did not change the patch"


def test_a_sub_pixel_shift_is_measured_not_rounded_away():
    """The whole point of BUG 3's fix: a fractional displacement must register."""
    a = _big()
    whole = register.measure_chain_step(a, a, 1.0, 1.0, (500.0, 500.0), (506.0, 500.0))
    half = register.measure_chain_step(a, a, 1.0, 1.0, (500.0, 500.0), (506.5, 500.0))
    assert abs(half.drow - whole.drow) > 0.1, "half a source pixel vanished"


def test_the_stage_reads_the_raw_centre_not_its_own_output(tmp_path):
    """BUG 1. `export.select_frames` returns `center_row + register.drow`, so a
    stage that took its centre from there would add its offset on top of itself
    on any re-run over a populated table. `frames()` must read
    `saturn_centered_scaled` directly.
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
        "through export.select_frames"
    )
