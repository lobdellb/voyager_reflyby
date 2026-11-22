"""Tests for `stages/register_jump.py`: the persisted jump metric.

No image loads anywhere here -- the stage is pure arithmetic over `register`,
`saturn_centered_scaled` and `image_cog`, so fixtures build those tables
directly rather than running the real correlator.
"""

import datetime as dt
import sqlite3

import pytest

from voyager_flyby import config, db
from voyager_flyby.stages.ingest import SCHEMA as METADATA_SCHEMA
from voyager_flyby.stages.register import SCHEMA as REGISTER_SCHEMA
from voyager_flyby.stages.register_jump import COLUMNS, RegisterJumpStage, attribution
from voyager_flyby.stages.saturn_centered_scaled import SCHEMA as SCALED_SCHEMA

NA = "IMAGING SCIENCE SUBSYSTEM - NARROW ANGLE"


def _build_db(frames: list[dict]) -> sqlite3.Connection:
    """One row per frame: image_metadata + saturn_centered_scaled + register,
    plus image_cog when `cog_row` is given.

    Required keys: product_id, zoom, center_row, center_col, canvas_drow,
    canvas_dcol, status, chain_id. Optional: cog_row, cog_col, shift_drow,
    shift_dcol, is_used (default 1).
    """
    conn = sqlite3.connect(":memory:", detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    db.ensure_pipeline_state(conn)
    conn.executescript(METADATA_SCHEMA)
    conn.executescript(SCALED_SCHEMA)
    conn.executescript(
        "CREATE TABLE IF NOT EXISTS image_cog (product_id TEXT PRIMARY KEY, "
        "cog_row REAL, cog_col REAL, cog_spread_px REAL, cog_edge_dist_px REAL)"
    )
    conn.executescript(
        "CREATE TABLE IF NOT EXISTS histogram_norm "
        "(product_id TEXT PRIMARY KEY, p01 REAL, p99 REAL)"
    )
    conn.executescript(REGISTER_SCHEMA)

    for i, f in enumerate(frames):
        pid = f["product_id"]
        conn.execute(
            "INSERT INTO image_metadata (product_id, image_time, instrument_name, is_used) "
            "VALUES (?, ?, ?, ?)",
            (pid, dt.datetime(1980, 9, 1, 0, i, tzinfo=dt.UTC), NA, f.get("is_used", 1)),
        )
        conn.execute(
            "INSERT INTO saturn_centered_scaled (product_id, regime, centering, zoom, "
            "center_row, center_col) VALUES (?, 'A', 'saturn', ?, ?, ?)",
            (pid, f["zoom"], f["center_row"], f["center_col"]),
        )
        conn.execute("INSERT INTO histogram_norm VALUES (?, 0.0, 100.0)", (pid,))
        if f.get("cog_row") is not None:
            conn.execute(
                "INSERT INTO image_cog (product_id, cog_row, cog_col) VALUES (?, ?, ?)",
                (pid, f["cog_row"], f["cog_col"]),
            )
        conn.execute(
            "INSERT INTO register (product_id, drow, dcol, canvas_drow, canvas_dcol, "
            "shift_drow, shift_dcol, agreement, candidate_rank, zoom_used, work_px, "
            "chain_id, status) VALUES (?, 0.0, 0.0, ?, ?, ?, ?, NULL, NULL, ?, 100, ?, ?)",
            (
                pid,
                f["canvas_drow"],
                f["canvas_dcol"],
                f.get("shift_drow"),
                f.get("shift_dcol"),
                f["zoom"],
                f["chain_id"],
                f["status"],
            ),
        )
    conn.commit()
    return conn


# --------------------------------------------------------------------------
# attribution(): the ratio split, in isolation
# --------------------------------------------------------------------------


def test_attribution_pure_correlator():
    assert attribution(shift_px=300.0, dtarget_px=0.0) == "correlator"


def test_attribution_pure_anchor():
    assert attribution(shift_px=0.0, dtarget_px=300.0) == "anchor"


def test_attribution_both():
    assert attribution(shift_px=100.0, dtarget_px=100.0) == "both"


def test_attribution_boundaries_are_strict():
    r = config.REGISTER_JUMP_CORRELATOR_RATIO
    # Exactly at the ratio: not strictly over it, so 'both', not 'correlator'.
    assert attribution(shift_px=r, dtarget_px=1.0 - r) == "both"


def test_attribution_nothing_moved_is_both_not_a_zero_division():
    assert attribution(shift_px=0.0, dtarget_px=0.0) == "both"


# --------------------------------------------------------------------------
# the stage, end to end against a fabricated chain
# --------------------------------------------------------------------------


def test_the_stage_computes_e_and_delta_e_for_a_simple_chain():
    """One chain: seed, a pure-correlator jump, a pure-anchor jump, a 'both' jump.

    Every number here is hand-worked (see turns/30/plan.md §5):

    F1 seed:        target=(0,0),   canvas=(0,0)     -> e=0
    F2 correlator:  target=(0,0),   canvas=(300,0), shift=(300,0)
                    -> e=300, delta_e=300, shift_px=300, dtarget_px=0 -> correlator
    F3 anchor:      target=(-100,0) (cog=(-100,0)), canvas=(300,0) (unmatched)
                    -> e=400, delta_e=100, shift_px=None(0), dtarget_px=100 -> anchor
    F4 both:        target=(-200,0) (cog=(-200,0)), canvas=(400,0), shift=(100,0)
                    -> e=600, delta_e=200, shift_px=100, dtarget_px=100 -> both
    """
    frames = [
        dict(
            product_id="F1",
            zoom=1.0,
            center_row=0.0,
            center_col=0.0,
            cog_row=0.0,
            cog_col=0.0,
            canvas_drow=0.0,
            canvas_dcol=0.0,
            status="seeded",
            chain_id=1,
        ),
        dict(
            product_id="F2",
            zoom=1.0,
            center_row=0.0,
            center_col=0.0,
            cog_row=0.0,
            cog_col=0.0,
            canvas_drow=300.0,
            canvas_dcol=0.0,
            shift_drow=300.0,
            shift_dcol=0.0,
            status="chained",
            chain_id=1,
        ),
        dict(
            product_id="F3",
            zoom=1.0,
            center_row=0.0,
            center_col=0.0,
            cog_row=-100.0,
            cog_col=0.0,
            canvas_drow=300.0,
            canvas_dcol=0.0,
            status="unmatched",  # shift_drow/dcol left None
            chain_id=1,
        ),
        dict(
            product_id="F4",
            zoom=1.0,
            center_row=0.0,
            center_col=0.0,
            cog_row=-200.0,
            cog_col=0.0,
            canvas_drow=400.0,
            canvas_dcol=0.0,
            shift_drow=100.0,
            shift_dcol=0.0,
            status="chained",
            chain_id=1,
        ),
    ]
    conn = _build_db(frames)
    RegisterJumpStage().run(conn)
    rows = {r["product_id"]: r for r in conn.execute("SELECT * FROM register_jump")}

    assert rows["F1"]["e"] == pytest.approx(0.0)
    assert rows["F1"]["delta_e"] is None
    assert rows["F1"]["attribution"] == "n/a"

    assert rows["F2"]["e"] == pytest.approx(300.0)
    assert rows["F2"]["delta_e"] == pytest.approx(300.0)
    assert rows["F2"]["shift_px"] == pytest.approx(300.0)
    assert rows["F2"]["dtarget_px"] == pytest.approx(0.0)
    assert rows["F2"]["attribution"] == "correlator"

    assert rows["F3"]["e"] == pytest.approx(400.0)
    assert rows["F3"]["delta_e"] == pytest.approx(100.0)
    assert rows["F3"]["shift_px"] is None, "no shift was measured; must not fabricate 0.0"
    assert rows["F3"]["dtarget_px"] == pytest.approx(100.0)
    assert rows["F3"]["attribution"] == "anchor"

    assert rows["F4"]["e"] == pytest.approx(600.0)
    assert rows["F4"]["delta_e"] == pytest.approx(200.0)
    assert rows["F4"]["shift_px"] == pytest.approx(100.0)
    assert rows["F4"]["dtarget_px"] == pytest.approx(100.0)
    assert rows["F4"]["attribution"] == "both"


def test_a_chain_seed_has_no_delta_e_even_mid_run():
    """A new chain's first frame has no predecessor *in that chain* to jump from,
    regardless of what came before it in render order."""
    frames = [
        dict(
            product_id="A1",
            zoom=1.0,
            center_row=0.0,
            center_col=0.0,
            cog_row=0.0,
            cog_col=0.0,
            canvas_drow=0.0,
            canvas_dcol=0.0,
            status="seeded",
            chain_id=1,
        ),
        dict(
            product_id="A2",
            zoom=1.0,
            center_row=0.0,
            center_col=0.0,
            cog_row=500.0,
            cog_col=0.0,
            canvas_drow=0.0,
            canvas_dcol=0.0,
            status="seeded",  # chain_breaks fired: a new chain, not a jump
            chain_id=2,
        ),
    ]
    conn = _build_db(frames)
    RegisterJumpStage().run(conn)
    rows = {r["product_id"]: r for r in conn.execute("SELECT * FROM register_jump")}
    assert rows["A2"]["delta_e"] is None
    assert rows["A2"]["attribution"] == "n/a"


def test_no_cog_means_every_derived_column_is_null_and_propagates():
    """A frame with no CoG gets NULL e/delta_e/attribution, and so does the
    *next* frame in its chain, since there is no `e(t-1)` to jump from."""
    frames = [
        dict(
            product_id="N1",
            zoom=1.0,
            center_row=0.0,
            center_col=0.0,
            cog_row=0.0,
            cog_col=0.0,
            canvas_drow=0.0,
            canvas_dcol=0.0,
            status="seeded",
            chain_id=1,
        ),
        dict(
            product_id="N2",
            zoom=1.0,
            center_row=0.0,
            center_col=0.0,
            cog_row=None,  # no CoG this frame
            cog_col=None,
            canvas_drow=50.0,
            canvas_dcol=0.0,
            shift_drow=50.0,
            shift_dcol=0.0,
            status="chained",
            chain_id=1,
        ),
        dict(
            product_id="N3",
            zoom=1.0,
            center_row=0.0,
            center_col=0.0,
            cog_row=0.0,
            cog_col=0.0,
            canvas_drow=60.0,
            canvas_dcol=0.0,
            shift_drow=10.0,
            shift_dcol=0.0,
            status="chained",
            chain_id=1,
        ),
    ]
    conn = _build_db(frames)
    RegisterJumpStage().run(conn)
    rows = {r["product_id"]: r for r in conn.execute("SELECT * FROM register_jump")}

    assert rows["N2"]["e"] is None
    assert rows["N2"]["delta_e"] is None
    assert rows["N2"]["attribution"] == "n/a"

    # N3 has a perfectly good CoG, but N2 (its predecessor) did not, so there
    # is no e(t-1) to measure a rise from.
    assert rows["N3"]["e"] is not None
    assert rows["N3"]["delta_e"] is None
    assert rows["N3"]["attribution"] == "n/a"


def test_an_excluded_frame_in_register_never_appears():
    """A `register` row for a product the film's frame selection would not select
    (here: `is_used = 0`, an orphan row per the project's own documented
    behavior) must not appear in `register_jump` -- it must walk the frame
    list `register` itself chained over, never a naive re-query against
    `register` alone. This is the likeliest-bug test named in turns/30/plan.md §6.
    """
    frames = [
        dict(
            product_id="U1",
            zoom=1.0,
            center_row=0.0,
            center_col=0.0,
            cog_row=0.0,
            cog_col=0.0,
            canvas_drow=0.0,
            canvas_dcol=0.0,
            status="seeded",
            chain_id=1,
        ),
        dict(
            product_id="U2_ORPHAN",
            zoom=1.0,
            center_row=0.0,
            center_col=0.0,
            cog_row=0.0,
            cog_col=0.0,
            canvas_drow=999.0,
            canvas_dcol=0.0,
            shift_drow=999.0,
            shift_dcol=0.0,
            status="chained",
            chain_id=1,
            is_used=0,  # excluded downstream of when `register` wrote this row
        ),
    ]
    conn = _build_db(frames)
    RegisterJumpStage().run(conn)
    ids = {r["product_id"] for r in conn.execute("SELECT product_id FROM register_jump")}
    assert ids == {"U1"}


def test_the_stage_is_resumable():
    """Rows already recorded are not rewritten -- mutate the input without
    clearing pipeline_state and confirm the stored value does not move; then
    clear it for one product and confirm it does.
    """
    frames = [
        dict(
            product_id="R1",
            zoom=1.0,
            center_row=0.0,
            center_col=0.0,
            cog_row=0.0,
            cog_col=0.0,
            canvas_drow=0.0,
            canvas_dcol=0.0,
            status="seeded",
            chain_id=1,
        ),
        dict(
            product_id="R2",
            zoom=1.0,
            center_row=0.0,
            center_col=0.0,
            cog_row=0.0,
            cog_col=0.0,
            canvas_drow=50.0,
            canvas_dcol=0.0,
            shift_drow=50.0,
            shift_dcol=0.0,
            status="chained",
            chain_id=1,
        ),
    ]
    conn = _build_db(frames)
    RegisterJumpStage().run(conn)
    first = dict(conn.execute("SELECT product_id, e FROM register_jump").fetchall())
    assert first["R2"] == pytest.approx(50.0)

    # Mutate the input in place, pipeline_state untouched: a resumable stage
    # must not notice.
    conn.execute("UPDATE register SET canvas_drow = 9999.0 WHERE product_id = 'R2'")
    conn.commit()
    RegisterJumpStage().run(conn)
    unchanged = dict(conn.execute("SELECT product_id, e FROM register_jump").fetchall())
    assert unchanged["R2"] == pytest.approx(50.0), "already-recorded row must not be rewritten"

    # Now clear just that product's state and confirm it IS picked up.
    db.clear_state(conn, "register_jump", "R2")
    RegisterJumpStage().run(conn)
    updated = dict(conn.execute("SELECT product_id, e FROM register_jump").fetchall())
    assert updated["R2"] == pytest.approx(9999.0)
    assert updated["R1"] == pytest.approx(0.0), "untouched row must be unaffected"


def test_each_row_stamps_the_inputs_it_combined():
    """Turn 35: the `register` offset and base zoom behind each `e` are
    recorded, so a `register` re-run (or a base rebuilt under it) marks the
    row stale instead of leaving a ranking that mixes two scales (`KI-45`)."""
    from voyager_flyby import pipeline

    frames = [
        dict(product_id="S1", zoom=1.5, center_row=0.0, center_col=0.0, cog_row=0.0,
             cog_col=0.0, canvas_drow=0.0, canvas_dcol=0.0, status="seeded", chain_id=1),
        dict(product_id="S2", zoom=2.0, center_row=0.0, center_col=0.0, cog_row=0.0,
             cog_col=0.0, canvas_drow=7.0, canvas_dcol=-3.0, shift_drow=7.0, shift_dcol=-3.0,
             status="chained", chain_id=1),
    ]  # fmt: skip
    conn = _build_db(frames)
    stage = RegisterJumpStage()
    stage.run(conn)
    rows = {r["product_id"]: r for r in conn.execute("SELECT * FROM register_jump")}
    assert (rows["S2"]["in_register_canvas_drow"], rows["S2"]["in_register_canvas_dcol"]) == (
        7.0,
        -3.0,
    )
    assert rows["S2"]["in_base_zoom"] == 2.0
    assert pipeline.stamp_report(conn, stage) == (set(), [])

    conn.execute("UPDATE register SET canvas_drow = 8.0 WHERE product_id = 'S2'")
    assert pipeline.stamp_report(conn, stage)[0] == {"S2"}


def test_a_stale_table_shape_fails_immediately():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE register_jump (product_id TEXT PRIMARY KEY, e REAL, stale REAL)")
    with pytest.raises(RuntimeError, match="drop the table"):
        db.assert_schema(conn, "register_jump", COLUMNS)
