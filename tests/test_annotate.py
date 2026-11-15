"""Tests for `annotate.py`: the jump-correction tool's core logic, no Flask."""

import datetime as dt
import math
import pickle

import numpy as np
import pytest

from voyager_flyby import annotate, config, db, export, placement
from voyager_flyby.stages.cog import SCHEMA as COG_SCHEMA
from voyager_flyby.stages.ingest import SCHEMA as METADATA_SCHEMA
from voyager_flyby.stages.ingest import pickle_path
from voyager_flyby.stages.normalize import SCHEMA as NORM_SCHEMA
from voyager_flyby.stages.orb_solve import SCHEMA as ORB_SOLVE_SCHEMA
from voyager_flyby.stages.register import SCHEMA as REGISTER_SCHEMA
from voyager_flyby.stages.register_jump import SCHEMA as REGISTER_JUMP_SCHEMA
from voyager_flyby.stages.rotation_fix import SCHEMA as ROTATION_FIX_SCHEMA
from voyager_flyby.stages.saturn_centered_scaled import SCHEMA as SCALED_SCHEMA
from voyager_flyby.stages.spice import SCHEMA_GEOMETRY

CAMERA = config.INSTRUMENT_WA  # 1980-11-12 falls in the WA camera window

# --------------------------------------------------------------------------
# effective_geometry(): pure dict arithmetic, no DB
# --------------------------------------------------------------------------

_BASE = {"center_row": 500.0, "center_col": 500.0, "zoom": 2.0, "rotation_deg": 10.0}


def test_effective_geometry_with_no_override_is_unchanged():
    assert annotate.effective_geometry(_BASE, None) == _BASE


def test_effective_geometry_applies_translation_in_source_px():
    override = {
        "canvas_drow": 20.0,
        "canvas_dcol": -10.0,
        "rotation_delta_deg": 0.0,
        "scale_factor": 1.0,
    }
    eff = annotate.effective_geometry(_BASE, override)
    assert eff["center_row"] == pytest.approx(500.0 + 20.0 / 2.0)
    assert eff["center_col"] == pytest.approx(500.0 - 10.0 / 2.0)
    assert eff["zoom"] == 2.0
    assert eff["rotation_deg"] == 10.0


def test_effective_geometry_applies_rotation_and_scale():
    override = {
        "canvas_drow": 0.0,
        "canvas_dcol": 0.0,
        "rotation_delta_deg": 5.0,
        "scale_factor": 1.5,
    }
    eff = annotate.effective_geometry(_BASE, override)
    assert eff["rotation_deg"] == pytest.approx(15.0)
    assert eff["zoom"] == pytest.approx(3.0)


def test_effective_geometry_scale_factor_none_defaults_to_one():
    """A row saved before scale/rotation existed, or with a NULL scale --
    must not silently zero out the zoom."""
    override = {
        "canvas_drow": 0.0,
        "canvas_dcol": 0.0,
        "rotation_delta_deg": None,
        "scale_factor": None,
    }
    eff = annotate.effective_geometry(_BASE, override)
    assert eff["zoom"] == 2.0
    assert eff["rotation_deg"] == 10.0


def test_effective_geometry_pin_form_row_places_the_pin_absolutely():
    """A stored override is a pin: its centre is used as is, whatever the
    row it is applied to says; rotation and scale stay deltas on that row."""
    pin_row = {
        "pin_center_row": 612.25,
        "pin_center_col": 377.5,
        "rotation_delta_deg": -2.5,
        "scale_factor": 1.25,
    }
    eff = annotate.effective_geometry(_BASE, pin_row)
    assert (eff["center_row"], eff["center_col"]) == (612.25, 377.5)
    assert eff["rotation_deg"] == pytest.approx(7.5)
    assert eff["zoom"] == pytest.approx(2.5)
    moved = {**_BASE, "center_row": 100.0, "center_col": 900.0}
    eff2 = annotate.effective_geometry(moved, pin_row)
    assert (eff2["center_row"], eff2["center_col"]) == (612.25, 377.5)


def test_effective_geometry_pin_and_delta_paths_agree():
    """The tool previews a delta; the same edit saved as a pin (against the
    same row) must preview identically -- one formula, two input forms."""
    rng = np.random.default_rng(3)
    for _ in range(200):
        row = {
            "center_row": float(rng.uniform(-500, 1500)),
            "center_col": float(rng.uniform(-500, 1500)),
            "zoom": float(rng.uniform(0.3, 6.0)),
            "rotation_deg": float(rng.uniform(-60, 60)),
        }
        delta = {
            "canvas_drow": float(rng.uniform(-900, 900)),
            "canvas_dcol": float(rng.uniform(-900, 900)),
            "rotation_delta_deg": float(rng.uniform(-5, 5)),
            "scale_factor": float(rng.uniform(0.8, 1.2)),
        }
        pin = placement.pin_from_delta(export.preview_transform(row), **delta)
        pin_row = {
            "pin_center_row": pin.center_row,
            "pin_center_col": pin.center_col,
            "rotation_delta_deg": pin.rotation_delta_deg,
            "scale_factor": pin.scale_factor,
        }
        assert annotate.effective_geometry(row, pin_row) == annotate.effective_geometry(row, delta)


# --------------------------------------------------------------------------
# ellipse_canvas_points(): placed exactly like place_on_canvas
# --------------------------------------------------------------------------


def test_ellipse_canvas_points_centres_on_the_frame_when_saturn_col_matches_center():
    row = {
        "saturn_col": 500.0,
        "saturn_row": 500.0,
        "saturn_eq_radius_px": 50.0,
        "saturn_polar_radius_px": 40.0,
        "pole_pos_angle_deg": 0.0,
        "zoom": 1.0,
        "rotation_deg": 0.0,
        "center_row": 500.0,
        "center_col": 500.0,
    }
    pts = annotate.ellipse_canvas_points(row)
    half = config.EXPORT_CANVAS_SIZE / 2.0
    xs, ys = zip(*pts, strict=True)
    assert np.mean(xs) == pytest.approx(half, abs=1.5)
    assert np.mean(ys) == pytest.approx(half, abs=1.5)
    assert max(xs) - min(xs) == pytest.approx(80.0, abs=0.5)  # 2 * polar, pole_pa=0


def test_ellipse_canvas_points_offsets_when_prediction_disagrees_with_center():
    """When SPICE's predicted Saturn position differs from the frame's chosen
    placement centre, the ellipse must land off-canvas-centre by exactly that
    gap, scaled by zoom -- this is the whole point of drawing it."""
    row = {
        "saturn_col": 510.0,
        "saturn_row": 500.0,
        "saturn_eq_radius_px": 50.0,
        "saturn_polar_radius_px": 40.0,
        "pole_pos_angle_deg": 0.0,
        "zoom": 2.0,
        "rotation_deg": 0.0,
        "center_row": 500.0,
        "center_col": 500.0,
    }
    pts = annotate.ellipse_canvas_points(row)
    half = config.EXPORT_CANVAS_SIZE / 2.0
    xs, ys = zip(*pts, strict=True)
    # abs=1.5, not 0.5: linspace(0, 2*pi, n) repeats its endpoint, biasing the
    # mean of a discrete ring by a small, fixed amount unrelated to placement.
    assert np.mean(xs) == pytest.approx(half + 20.0, abs=1.5)  # (510-500)*zoom=20
    assert np.mean(ys) == pytest.approx(half, abs=1.5)


def test_ellipse_canvas_points_none_without_spice_data():
    row = {"saturn_col": None, "saturn_eq_radius_px": None}
    assert annotate.ellipse_canvas_points(row) is None


# --------------------------------------------------------------------------
# register_override: schema, round trip, stale-schema failure
# --------------------------------------------------------------------------


_STAMPS = {
    "authored_base_zoom": 2.0,
    "authored_base_rotation_deg": 10.0,
    "authored_base_center_row": 500.0,
    "authored_base_center_col": 480.0,
    "authored_register_drow": 7.5,
    "authored_register_dcol": None,
    "authored_rotation_fix_deg": -2.0,
    "authored_position_drow": 3.0,
    "authored_position_dcol": None,
}


def _save_pin(conn, pid, row, col, *, rot=0.0, scale=1.0, auto_refined=False, stamps=_STAMPS):
    annotate.save_override(
        conn,
        pid,
        pin_center_row=row,
        pin_center_col=col,
        rotation_delta_deg=rot,
        scale_factor=scale,
        auto_refined=auto_refined,
        e_at_flag=100.0,
        delta_e_at_flag=50.0,
        attribution_at_flag="anchor",
        stamps=stamps,
    )


def test_save_and_get_override_round_trip(conn):
    _save_pin(conn, "P0", 505.25, 477.0, rot=1.5, scale=1.02, auto_refined=True)
    row = annotate.get_override(conn, "P0")
    assert row["pin_center_row"] == 505.25
    assert row["pin_center_col"] == 477.0
    assert row["rotation_delta_deg"] == 1.5
    assert row["scale_factor"] == pytest.approx(1.02)
    assert row["auto_refined"] == 1
    assert row["attribution_at_flag"] == "anchor"
    assert {k: row[k] for k in annotate.ALL_STAMP_COLUMNS} == _STAMPS
    assert row["updated_at"] is not None


def test_save_override_requires_every_stamp(conn):
    with pytest.raises(ValueError, match="stamps"):
        _save_pin(conn, "P0", 1.0, 2.0, stamps={"authored_base_zoom": 1.0})


def test_get_override_is_none_when_absent(conn):
    assert annotate.get_override(conn, "NOPE") is None


def test_save_override_overwrites_not_accumulates(conn):
    _save_pin(conn, "P0", 505.0, 500.0)
    _save_pin(conn, "P0", 509.0, 500.0, auto_refined=True)
    assert annotate.get_override(conn, "P0")["pin_center_row"] == 509.0
    assert conn.execute("SELECT COUNT(*) FROM register_override").fetchone()[0] == 1


def test_ensure_schema_rejects_a_stale_table(conn):
    conn.execute("CREATE TABLE register_override (product_id TEXT PRIMARY KEY, extra TEXT)")
    conn.commit()
    with pytest.raises(RuntimeError):
        annotate.ensure_schema(conn)


def test_every_reader_refuses_the_legacy_delta_table(conn, images_dir):
    """Never mis-read a delta as a pin: the old shape is refused, by name."""
    _schema(conn)
    _frame(conn, images_dir, "F0", 0, status="seeded")
    conn.execute(annotate.LEGACY_SCHEMA)
    conn.commit()
    for call in (
        lambda: annotate.ensure_schema(conn),
        lambda: annotate.get_override(conn, "F0"),
        lambda: placement.FrameSequence.load(conn),
        lambda: annotate.frame_context(conn, "F0"),
    ):
        with pytest.raises(placement.LegacyOverrideTable, match="inv migrate-overrides"):
            call()


# --------------------------------------------------------------------------
# a full fixture: review_group / frame_context / auto_register
# --------------------------------------------------------------------------


def _frame(
    conn,
    images_dir,
    pid,
    hour,
    *,
    center_row=500.0,
    center_col=500.0,
    zoom=1.0,
    rotation_deg=0.0,
    saturn_col=500.0,
    saturn_row=500.0,
    status="chained",
    chain_id=1,
    e=None,
    delta_e=None,
    attribution="both",
    image_value=50.0,
    bright_at=None,
    rotation_fix=0.0,
    good_links=10,
    review_kind=None,
):
    conn.execute(
        "INSERT INTO image_metadata (product_id, image_time, instrument_name, filter_name, "
        "is_used) VALUES (?, ?, ?, 'CLEAR', 1)",
        (pid, dt.datetime(1980, 11, 12, hour, tzinfo=dt.UTC), CAMERA),
    )
    conn.execute("INSERT INTO histogram_norm VALUES (?, 0.0, 255.0)", (pid,))
    conn.execute(
        "INSERT INTO saturn_centered_scaled (product_id, regime, centering, zoom, "
        "rotation_deg, center_row, center_col) VALUES (?, 'A', 'saturn', ?, ?, ?, ?)",
        (pid, zoom, rotation_deg, center_row, center_col),
    )
    conn.execute(
        "INSERT INTO spice_geometry (product_id, has_pointing, saturn_col, saturn_row, "
        "saturn_eq_radius_px, saturn_polar_radius_px, pole_pos_angle_deg) "
        "VALUES (?, 1, ?, ?, 50.0, 40.0, 0.0)",
        (pid, saturn_col, saturn_row),
    )
    conn.execute(
        "INSERT INTO register (product_id, drow, dcol, canvas_drow, canvas_dcol, status, "
        "chain_id) VALUES (?, 0.0, 0.0, 0.0, 0.0, ?, ?)",
        (pid, status, chain_id),
    )
    conn.execute(
        "INSERT INTO register_jump (product_id, e, delta_e, shift_px, dtarget_px, attribution) "
        "VALUES (?, ?, ?, 10.0, 10.0, ?)",
        (pid, e, delta_e, attribution),
    )
    # the film's layers since turn 40: a rotation fix and an ORB position (zero here)
    conn.execute(
        "INSERT INTO rotation_fix (product_id, frame_index, applied_delta_deg) VALUES (?, ?, ?)",
        (pid, hour, rotation_fix),
    )
    conn.execute(
        "INSERT INTO orb_solve (product_id, frame_index, y_row, y_col, canvas_drow, canvas_dcol, "
        "drow, dcol, rotation_deg, pinned, n_links, good_links, component, component_size, "
        "component_pinned, review_kind, review_note) "
        "VALUES (?, ?, 0, 0, 0, 0, 0, 0, ?, 0, ?, ?, 0, 1, 0, ?, ?)",
        (
            pid,
            hour,
            rotation_deg + rotation_fix,
            good_links,
            good_links,
            review_kind,
            None if review_kind is None else f"note for {pid}",
        ),
    )
    image = np.full((1000, 1000), image_value, dtype=np.float32)
    if bright_at is not None:
        r, c = bright_at
        image[r - 15 : r + 15, c - 15 : c + 15] = 220.0
    with open(pickle_path(images_dir, pid), "wb") as f:
        pickle.dump(image, f, protocol=5)


def _save_delta(conn, pid, drow, dcol, *, rot=0.0, scale=1.0, auto_refined=False):
    """Save the way the tool does: a delta, stored as a pin."""
    return annotate.save_from_delta(
        conn,
        pid,
        canvas_drow=drow,
        canvas_dcol=dcol,
        rotation_delta_deg=rot,
        scale_factor=scale,
        auto_refined=auto_refined,
        e_at_flag=None,
        delta_e_at_flag=None,
        attribution_at_flag=None,
    )


def _position(conn, drow, dcol, zoom, where=""):
    """Set the ORB position layer (source px; canvas = source * zoom)."""
    conn.execute(
        f"UPDATE orb_solve SET drow = ?, dcol = ?, canvas_drow = ?, canvas_dcol = ? {where}",
        (drow, dcol, drow * zoom, dcol * zoom),
    )


def _schema(conn):
    conn.executescript(ORB_SOLVE_SCHEMA)
    conn.executescript(ROTATION_FIX_SCHEMA)
    conn.executescript(METADATA_SCHEMA)
    conn.executescript(NORM_SCHEMA)
    conn.executescript(SCALED_SCHEMA)
    conn.executescript(SCHEMA_GEOMETRY)
    conn.executescript(REGISTER_SCHEMA)
    conn.executescript(REGISTER_JUMP_SCHEMA)
    conn.executescript(COG_SCHEMA)


def test_review_group_lists_reviewed_frames_in_film_order_by_kind(conn, images_dir):
    _schema(conn)
    _frame(conn, images_dir, "F0", 0, status="seeded")
    _frame(conn, images_dir, "F1", 1, good_links=0, review_kind="no_links")
    _frame(conn, images_dir, "F2", 2, good_links=2, review_kind="few_links")
    _frame(conn, images_dir, "F3", 3, good_links=0, review_kind="no_links")
    conn.commit()
    assert [g["product_id"] for g in annotate.review_group(conn)] == ["F1", "F2", "F3"]
    group = annotate.review_group(conn, "no_links")
    assert [g["product_id"] for g in group] == ["F1", "F3"]
    assert group[0] == {
        "product_id": "F1",
        "frame_number": 1,
        "good_links": 0,
        "review_kind": "no_links",
        "review_note": "note for F1",
        "has_override": False,
    }
    with pytest.raises(ValueError, match="unknown review kind"):
        annotate.review_group(conn, "worst_10pct")


def test_review_group_marks_has_override(conn, images_dir):
    _schema(conn)
    _frame(conn, images_dir, "F0", 0, status="seeded")
    _frame(conn, images_dir, "F1", 1, review_kind="few_links")
    conn.commit()
    _save_delta(conn, "F1", 1.0, 0.0)
    assert annotate.review_group(conn)[0]["has_override"] is True


def test_review_group_counts_only_pins_saved_since_orb_solve_ran(conn, images_dir):
    """A pin the solve already saw does not make its frame done: every pin_conflict
    frame has one. A pin saved after the solve does."""
    _schema(conn)
    _frame(conn, images_dir, "F0", 0, status="seeded")
    _frame(conn, images_dir, "F1", 1, review_kind="pin_conflict")
    _frame(conn, images_dir, "F2", 2, review_kind="few_links")
    conn.commit()
    _save_delta(conn, "F1", 1.0, 0.0)
    db.mark_done(conn, "orb_solve")
    conn.commit()
    _save_delta(conn, "F2", 1.0, 0.0)
    flags = {g["product_id"]: g["has_override"] for g in annotate.review_group(conn)}
    assert flags == {"F1": False, "F2": True}


def test_review_group_is_empty_before_orb_solve_has_run(conn):
    conn.executescript(METADATA_SCHEMA)
    assert annotate.review_group(conn) == []


def test_frame_context_returns_prior_and_frame_number(conn, images_dir):
    _schema(conn)
    _frame(conn, images_dir, "F0", 0, status="seeded")
    _frame(conn, images_dir, "F1", 1, e=400.0, delta_e=400.0)
    conn.commit()
    ctx = annotate.frame_context(conn, "F1")
    assert ctx["frame_number"] == 1
    assert ctx["prior"]["product_id"] == "F0"
    assert ctx["current"]["product_id"] == "F1"


def test_frame_context_rows_are_composed_upto_position_not_override(conn, images_dir):
    """The tool overlays its candidate delta on base + rotation fix + ORB position;
    a saved override must not already be baked into `current`/`prior`, or the
    tool would apply it twice. `prior_final` is where the film puts the prior."""
    _schema(conn)
    _frame(conn, images_dir, "F0", 0, status="seeded", zoom=2.0, rotation_fix=-1.5)
    _frame(conn, images_dir, "F1", 1, zoom=2.0, rotation_fix=-1.5)
    _position(conn, 7.0, -3.0, 2.0)
    # register disagrees, and is not what the tool shows any more
    conn.execute("UPDATE register SET drow = 70.0, canvas_drow = 140.0")
    conn.commit()
    for pid in ("F0", "F1"):
        _save_delta(conn, pid, 40.0, 40.0, rot=2.0, scale=1.1)
    ctx = annotate.frame_context(conn, "F1")
    for row in (ctx["current"], ctx["prior"]):
        assert row["center_row"] == pytest.approx(507.0, abs=1e-9)
        assert row["center_col"] == pytest.approx(497.0, abs=1e-9)
        assert row["zoom"] == 2.0
        assert row["rotation_deg"] == pytest.approx(-1.5)
    assert ctx["rotation_fix_deg"] == -1.5
    final = ctx["prior_final"]
    assert final["center_row"] == pytest.approx(507.0 + 40.0 / 2.0, abs=1e-9)
    assert final["rotation_deg"] == pytest.approx(-1.5 + 2.0)  # the edit, on what was shown
    assert final["zoom"] == pytest.approx(2.2)


def test_frame_context_prior_is_none_for_the_first_frame(conn, images_dir):
    _schema(conn)
    _frame(conn, images_dir, "F0", 0, status="seeded")
    conn.commit()
    ctx = annotate.frame_context(conn, "F0")
    assert ctx["frame_number"] == 0
    assert ctx["prior"] is None


def test_frame_context_none_for_an_unknown_product(conn, images_dir):
    _schema(conn)
    _frame(conn, images_dir, "F0", 0, status="seeded")
    conn.commit()
    assert annotate.frame_context(conn, "NOPE") is None


def test_auto_register_recovers_a_manual_placement_near_the_true_shift(conn, images_dir):
    """F0's content has a bright patch at (500, 500) in source px; F1's
    content has the identical bright patch shifted by (6, -4) canvas px
    (zoom=1, so canvas px == source px here). A manual placement close to
    that true shift, refined within the configured radius, should land on
    it."""
    _schema(conn)
    _frame(conn, images_dir, "F0", 0, status="seeded", bright_at=(500, 500))
    _frame(conn, images_dir, "F1", 1, e=50.0, delta_e=50.0, bright_at=(506, 496))
    conn.commit()

    res = annotate.auto_register(
        conn, images_dir, "F1", manual_canvas_drow=5.0, manual_canvas_dcol=-3.0
    )
    assert res.drow == pytest.approx(6.0, abs=1.0)
    assert res.dcol == pytest.approx(-4.0, abs=1.0)


def test_auto_register_raises_without_a_prior_frame(conn, images_dir):
    _schema(conn)
    _frame(conn, images_dir, "F0", 0, status="seeded")
    conn.commit()
    with pytest.raises(ValueError):
        annotate.auto_register(
            conn, images_dir, "F0", manual_canvas_drow=0.0, manual_canvas_dcol=0.0
        )


def test_auto_register_uses_the_prior_frames_stored_pin(conn, images_dir):
    """The prior frame is cropped at its *effective* placement: F0 is pinned
    20 source px below its base centre, right on its bright patch. F1's patch
    sits at (526, 496); against the pinned prior the right total offset is
    (26, -4). Reading the prior un-pinned would aim 20 px off, outside the
    8 px search radius, and could not land there."""
    _schema(conn)
    _frame(conn, images_dir, "F0", 0, status="seeded", bright_at=(520, 500))
    _frame(conn, images_dir, "F1", 1, e=50.0, delta_e=50.0, bright_at=(526, 496))
    conn.commit()
    _save_delta(conn, "F0", 20.0, 0.0)  # zoom 1: pin at (520, 500)
    assert annotate.get_override(conn, "F0")["pin_center_row"] == 520.0

    res = annotate.auto_register(
        conn, images_dir, "F1", manual_canvas_drow=25.0, manual_canvas_dcol=-3.0
    )
    assert res.drow == pytest.approx(26.0, abs=1.0)
    assert res.dcol == pytest.approx(-4.0, abs=1.0)


# --------------------------------------------------------------------------
# the save path: delta -> pin, with authored-against stamps
# --------------------------------------------------------------------------


def test_save_from_delta_stores_the_pin_against_the_displayed_geometry(conn, images_dir):
    _schema(conn)
    _frame(conn, images_dir, "F0", 0, status="seeded")
    _frame(
        conn,
        images_dir,
        "F1",
        1,
        e=400.0,
        delta_e=400.0,
        zoom=2.5,
        rotation_deg=-4.0,
        center_row=480.0,
        center_col=520.0,
    )
    conn.execute(
        "UPDATE register SET drow = 7.5, dcol = -3.25, canvas_drow = 18.75, "
        "canvas_dcol = -8.125 WHERE product_id = 'F1'"
    )
    _position(conn, 7.5, -3.25, 2.5, "WHERE product_id = 'F1'")
    conn.commit()
    pin = _save_delta(conn, "F1", 30.0, -10.0, rot=-2.0, scale=1.05)
    row = annotate.get_override(conn, "F1")
    # displayed centre = base + ORB position; pin = that + delta / zoom
    assert row["pin_center_row"] == pytest.approx(480.0 + 7.5 + 30.0 / 2.5, abs=1e-12)
    assert row["pin_center_col"] == pytest.approx(520.0 - 3.25 - 10.0 / 2.5, abs=1e-12)
    assert (row["rotation_delta_deg"], row["scale_factor"]) == (-2.0, 1.05)
    assert tuple(pin) == tuple(placement.pin_from_row(row))
    assert {k: row[k] for k in annotate.STAMP_COLUMNS} == {
        "authored_base_zoom": 2.5,
        "authored_base_rotation_deg": -4.0,
        "authored_base_center_row": 480.0,
        "authored_base_center_col": 520.0,
        "authored_register_drow": 7.5,
        "authored_register_dcol": -3.25,
    }
    assert {k: row[k] for k in annotate.ALIGN_STAMP_COLUMNS} == {
        "authored_rotation_fix_deg": 0.0,
        "authored_position_drow": 7.5,
        "authored_position_dcol": -3.25,
    }
    # and the film shows exactly the edit the tool previewed
    ctx = annotate.frame_context(conn, "F1")
    want = annotate.effective_geometry(
        ctx["current"],
        {
            "canvas_drow": 30.0,
            "canvas_dcol": -10.0,
            "rotation_delta_deg": -2.0,
            "scale_factor": 1.05,
        },
    )
    got = placement.FrameSequence.load(conn).transform("F1")._asdict()
    for k in want:
        assert got[k] == pytest.approx(want[k], abs=1e-9), k


def test_save_from_delta_refuses_a_frame_outside_the_film(conn, images_dir):
    _schema(conn)
    _frame(conn, images_dir, "F0", 0, status="seeded")
    conn.commit()
    with pytest.raises(ValueError, match="not in the export frame list"):
        _save_delta(conn, "NOPE", 1.0, 1.0)


def test_a_pin_holds_when_the_position_layer_changes(conn, images_dir):
    """Brief §2.3: a re-solve cannot move a frame the user placed -- and does move
    one the user did not."""
    _schema(conn)
    _frame(conn, images_dir, "F0", 0, status="seeded", zoom=2.0)
    _frame(conn, images_dir, "F1", 1, zoom=2.0)
    _frame(conn, images_dir, "F2", 2, zoom=2.0)
    _position(conn, 7.0, -3.0, 2.0)
    conn.commit()
    _save_delta(conn, "F1", 20.0, 20.0, rot=-2.5, scale=1.01)
    before = placement.FrameSequence.load(conn)

    _position(conn, 47.0, -28.0, 2.0)
    conn.commit()
    after = placement.FrameSequence.load(conn)

    assert after.transform("F1") == before.transform("F1")  # pinned: unchanged, exactly
    for pid in ("F0", "F2"):  # unpinned: moved by the new position
        b, a = before.transform(pid), after.transform(pid)
        assert a.center_row == pytest.approx(b.center_row + 40.0, abs=1e-9)
        assert a.center_col == pytest.approx(b.center_col - 25.0, abs=1e-9)
    # the pinned frame's position layer did move -- the pin overrides it
    assert after.transform("F1", upto="position") != before.transform("F1", upto="position")


def test_a_save_on_a_corrected_frame_keeps_the_rotation_it_was_shown_at(conn, images_dir):
    """The tool shows the rotation correction; the pin stores rotation relative to
    the base. A save with no rotation edit keeps exactly what was shown, and one
    with an edit adds it to what was shown -- not to the uncorrected schedule."""
    _schema(conn)
    _frame(conn, images_dir, "F0", 0, status="seeded", rotation_deg=10.0, rotation_fix=-2.7)
    _frame(conn, images_dir, "F1", 1, rotation_deg=10.0, rotation_fix=-2.7)
    conn.commit()
    shown = annotate.frame_context(conn, "F1")["current"]["rotation_deg"]
    assert shown == pytest.approx(7.3)
    _save_delta(conn, "F1", 5.0, 0.0)
    assert annotate.get_override(conn, "F1")["rotation_delta_deg"] == pytest.approx(-2.7)
    assert placement.FrameSequence.load(conn).transform("F1").rotation_deg == pytest.approx(7.3)
    _save_delta(conn, "F1", 5.0, 0.0, rot=0.5)
    assert placement.FrameSequence.load(conn).transform("F1").rotation_deg == pytest.approx(7.8)
    # and F0's pinned-rotation-free neighbour still gets the correction
    _save_delta(conn, "F0", 1.0, 0.0)
    assert placement.FrameSequence.load(conn).transform("F0").rotation_deg == pytest.approx(7.3)


def test_override_review_flags_a_rotation_delta_on_a_changed_base_only(conn, images_dir):
    _schema(conn)
    _frame(conn, images_dir, "F0", 0, status="seeded", zoom=2.0, rotation_deg=5.0)
    _frame(conn, images_dir, "F1", 1, e=400.0, delta_e=400.0, zoom=2.0, rotation_deg=5.0)
    _frame(conn, images_dir, "F2", 2, e=300.0, delta_e=300.0, zoom=2.0, rotation_deg=5.0)
    conn.commit()
    _save_delta(conn, "F1", 10.0, 0.0)  # translation only
    _save_delta(conn, "F2", 10.0, 0.0, rot=-2.5)  # rotation delta
    assert placement.FrameSequence.load(conn).override_review() == []

    # the schedule moves every frame's rotation and zoom
    conn.execute("UPDATE saturn_centered_scaled SET rotation_deg = 6.0, zoom = 2.2")
    conn.commit()
    review = placement.FrameSequence.load(conn).override_review()
    assert [pid for pid, _ in review] == ["F2"]  # the translation pin is absolute: no review
    assert "rotation delta -2.5" in review[0][1] and "now 6.000000" in review[0][1]
    assert "scale" not in review[0][1]  # F2 has no scale delta

    # a scale delta is checked against the zoom stamp
    _save_delta(conn, "F1", 10.0, 0.0, scale=1.1)  # re-authored at zoom 2.2
    assert [p for p, _ in placement.FrameSequence.load(conn).override_review()] == ["F2"]
    conn.execute("UPDATE saturn_centered_scaled SET zoom = 2.0 WHERE product_id = 'F1'")
    conn.commit()
    review = dict(placement.FrameSequence.load(conn).override_review())
    assert set(review) == {"F1", "F2"} and "scale factor x1.1" in review["F1"]


def test_override_review_lists_a_pinned_film_frame_with_no_base(conn, images_dir):
    _schema(conn)
    _frame(conn, images_dir, "F0", 0, status="seeded")
    _frame(conn, images_dir, "F1", 1, e=400.0, delta_e=400.0)
    conn.commit()
    _save_delta(conn, "F1", 10.0, 0.0)
    conn.execute("DELETE FROM saturn_centered_scaled WHERE product_id = 'F1'")
    conn.commit()
    seq = placement.FrameSequence.load(conn)
    assert seq.pin("F1") is None  # cannot be applied...
    assert seq.override_review() == [("F1", "no base geometry: the override cannot be applied")]


# --------------------------------------------------------------------------
# the one-off migration: delta form -> pins
# --------------------------------------------------------------------------

# product_id -> legacy (canvas_drow, canvas_dcol, rotation_delta_deg, scale_factor)
LEGACY_OVERRIDES = {
    "F1": (12.0, -8.0, 0.0, 1.0),
    "F2": (-30.0, 45.0, -2.5, 1.008),
    "F3": (None, 6.0, None, None),  # NULLs read as "no change"
}
# product_id -> base (zoom, rotation_deg, center_row, center_col), register (drow, dcol)
LEGACY_FRAMES = {
    "F0": ((1.5, 3.0, 500.0, 500.0), (0.0, 0.0)),
    "F1": ((2.0, -4.0, 480.0, 520.0), (7.5, -3.25)),
    "F2": ((3.0, 10.0, 455.5, 505.0), (-11.0, 4.0)),
    "F3": ((0.8, 0.0, 500.0, 500.0), (None, None)),
}


def _legacy_db(conn, images_dir):
    """A database with the pre-turn-35 delta-form `register_override`."""
    _schema(conn)
    for i, (pid, ((zoom, rot, crow, ccol), (drow, dcol))) in enumerate(LEGACY_FRAMES.items()):
        _frame(
            conn,
            images_dir,
            pid,
            i,
            zoom=zoom,
            rotation_deg=rot,
            center_row=crow,
            center_col=ccol,
            status="seeded" if i == 0 else "chained",
            e=100.0 * i,
            delta_e=None if i == 0 else 100.0 * i,
        )
        conn.execute(
            "UPDATE register SET drow = ?, dcol = ? WHERE product_id = ?", (drow, dcol, pid)
        )
    conn.execute(annotate.LEGACY_SCHEMA)
    for pid, (cdr, cdc, rot, scale) in LEGACY_OVERRIDES.items():
        conn.execute(
            f"INSERT INTO register_override ({annotate.LEGACY_COLUMNS}) "
            "VALUES (?, ?, ?, ?, ?, 1, 12.5, 3.5, 'anchor', ?)",
            (pid, cdr, cdc, rot, scale, f"2026-10-2{pid[-1]}T00:00:00+00:00"),
        )
    conn.commit()


def _legacy_final(pid):
    """The pre-migration film geometry, by the old arithmetic, independently:
    centre = base + drow + canvas_d / zoom; rotation and zoom deltas on the base."""
    (zoom, rot, crow, ccol), (drow, dcol) = LEGACY_FRAMES[pid]
    cdr, cdc, drot, scale = LEGACY_OVERRIDES[pid]
    return placement.Transform(
        zoom * (1.0 if scale is None else scale),
        rot + (drot or 0.0),
        crow + (drow or 0.0) + (cdr or 0.0) / zoom,
        ccol + (dcol or 0.0) + (cdc or 0.0) / zoom,
    )


def _rows(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM register_override ORDER BY product_id")]


def _assert_close(got, want, tol=1e-9):
    for field in placement.Transform._fields:
        assert getattr(got, field) == pytest.approx(getattr(want, field), abs=tol), field


def test_migration_of_a_ki45_database_pins_what_the_film_rendered(conn, images_dir):
    """A delta-form database may still hold `KI-45` rows, whose `canvas_*` were
    scaled at an old zoom. Its film was built from `drow/dcol`, so that is what
    the pins must reproduce, and an unpinned frame with such a row (F0 here) must
    not make the migration refuse."""
    _legacy_db(conn, images_dir)
    assert "F0" not in LEGACY_OVERRIDES
    conn.execute("UPDATE register SET canvas_drow = 999.0, canvas_dcol = -999.0")
    conn.commit()

    assert annotate.migrate_overrides_to_pins(conn)["status"] == "migrated"

    for pid in LEGACY_OVERRIDES:
        want = _legacy_final(pid)
        row = annotate.get_override(conn, pid)
        assert row["pin_center_row"] == pytest.approx(want.center_row, abs=1e-9)
        assert row["pin_center_col"] == pytest.approx(want.center_col, abs=1e-9)


def test_migration_pins_equal_the_pre_migration_final(conn, images_dir):
    _legacy_db(conn, images_dir)
    legacy_rows = _rows(conn)

    report = annotate.migrate_overrides_to_pins(conn)
    assert report["status"] == "migrated" and report["rows"] == 3
    assert report["film_frames_checked"] == 4 and report["overrides_in_film"] == 3
    assert report["max_film_change"] <= annotate.MIGRATION_TOL
    assert placement.override_shape(conn) == "pin"
    assert not conn.in_transaction

    seq = placement.FrameSequence.load(conn)
    for old in legacy_rows:
        pid = old["product_id"]
        want = _legacy_final(pid)
        row = annotate.get_override(conn, pid)
        assert row["pin_center_row"] == pytest.approx(want.center_row, abs=1e-9)
        assert row["pin_center_col"] == pytest.approx(want.center_col, abs=1e-9)
        cdr, cdc, drot, scale = LEGACY_OVERRIDES[pid]
        assert row["rotation_delta_deg"] == (drot or 0.0)
        assert row["scale_factor"] == (1.0 if scale is None else scale)
        _assert_close(seq.transform(pid), want)
        # stamps: the frame's base and register as they were
        (zoom, rot, crow, ccol), (drow, dcol) = LEGACY_FRAMES[pid]
        assert (
            row["authored_base_zoom"],
            row["authored_base_rotation_deg"],
            row["authored_base_center_row"],
            row["authored_base_center_col"],
            row["authored_register_drow"],
            row["authored_register_dcol"],
        ) == (zoom, rot, crow, ccol, drow, dcol)
        # carried over untouched, authoring time included
        for k in (
            "auto_refined",
            "e_at_flag",
            "delta_e_at_flag",
            "attribution_at_flag",
            "updated_at",
        ):
            assert row[k] == old[k], k
    # an unpinned frame is untouched
    _assert_close(seq.transform("F0"), placement.Transform(1.5, 3.0, 500.0, 500.0))


def test_migration_is_idempotent(conn, images_dir):
    _legacy_db(conn, images_dir)
    assert annotate.migrate_overrides_to_pins(conn)["status"] == "migrated"
    after_first = _rows(conn)
    assert annotate.migrate_overrides_to_pins(conn) == {"status": "already", "rows": 3}
    assert _rows(conn) == after_first


def test_migration_with_no_table_is_a_no_op(conn, images_dir):
    _schema(conn)
    _frame(conn, images_dir, "F0", 0, status="seeded")
    conn.commit()
    assert annotate.migrate_overrides_to_pins(conn) == {"status": "absent", "rows": 0}
    assert placement.override_shape(conn) is None


def _assert_legacy_intact(conn, legacy_rows):
    assert placement.override_shape(conn) == "legacy"
    assert _rows(conn) == legacy_rows
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "register_override_new" not in tables
    assert not conn.in_transaction


def test_migration_rolls_back_when_verification_fails(conn, images_dir, monkeypatch):
    """A pin written 1e-6 px off is caught before anything is dropped."""
    _legacy_db(conn, images_dir)
    legacy_rows = _rows(conn)
    real = annotate._migrated_row

    def off_by_a_hair(old, pin, stamps):
        if old["product_id"] == "F2":
            pin = pin._replace(center_row=pin.center_row + 1e-6)
        return real(old, pin, stamps)

    monkeypatch.setattr(annotate, "_migrated_row", off_by_a_hair)
    with pytest.raises(annotate.MigrationCheckFailed, match="F2"):
        annotate.migrate_overrides_to_pins(conn)
    _assert_legacy_intact(conn, legacy_rows)


def test_migration_rolls_back_a_failure_after_the_drop(conn, images_dir, monkeypatch):
    """DDL is transactional here: a failure after DROP/RENAME restores the old table."""
    _legacy_db(conn, images_dir)
    legacy_rows = _rows(conn)

    def boom(*args, **kwargs):
        raise RuntimeError("planted failure after the swap")

    monkeypatch.setattr(annotate.db, "assert_schema", boom)
    with pytest.raises(RuntimeError, match="planted failure"):
        annotate.migrate_overrides_to_pins(conn)
    monkeypatch.undo()
    _assert_legacy_intact(conn, legacy_rows)
    assert annotate.migrate_overrides_to_pins(conn)["status"] == "migrated"  # and can still run


def test_migration_refuses_an_override_on_a_frame_with_no_base(conn, images_dir):
    _legacy_db(conn, images_dir)
    conn.execute("DELETE FROM saturn_centered_scaled WHERE product_id = 'F3'")
    conn.commit()
    legacy_rows = _rows(conn)
    with pytest.raises(RuntimeError, match="no base geometry"):
        annotate.migrate_overrides_to_pins(conn)
    _assert_legacy_intact(conn, legacy_rows)


# --------------------------------------------------------------------------
# checked-in backup: format 2, and format-1 import
# --------------------------------------------------------------------------


def test_export_import_overrides_round_trip_v2(conn, images_dir, tmp_path):
    import json

    _schema(conn)
    _frame(conn, images_dir, "F0", 0, status="seeded", e=0.0, delta_e=None)
    _frame(conn, images_dir, "F1", 1, e=400.0, delta_e=400.0, zoom=2.0)
    conn.commit()
    _save_delta(conn, "F1", -12.5, 7.0, rot=1.5, scale=0.98, auto_refined=True)
    path = tmp_path / "overrides.json"
    assert annotate.export_overrides(conn, path) == 1

    doc = json.loads(path.read_text())
    assert doc["format"] == 2 and doc["count"] == 1
    assert "pin_center_row/pin_center_col" in doc["units"]
    entry = doc["overrides"][0]
    assert set(annotate.COLUMN_NAMES) <= set(entry)
    assert entry["pin_center_row"] == pytest.approx(500.0 - 12.5 / 2.0)
    assert entry["context"]["prior_product_id"] == "F0"
    assert entry["context"]["frame_number"] == 1
    assert entry["context"]["base_zoom"] == 2.0

    before = dict(annotate.get_override(conn, "F1"))
    conn.execute("DELETE FROM register_override")
    conn.commit()
    assert annotate.import_overrides(conn, path) == 1
    assert dict(annotate.get_override(conn, "F1")) == before


def _v1_doc(conn) -> dict:
    """A format-1 file as the pre-turn-35 `export_overrides` wrote it: the
    delta-form row plus its `context` (the same `_CONTEXT_SQL`)."""
    entries = []
    for r in conn.execute("SELECT * FROM register_override ORDER BY product_id"):
        ctx = conn.execute(annotate._CONTEXT_SQL, (r["product_id"],)).fetchone()
        context = {k: ctx[k] for k in ctx.keys()}
        context["image_time"] = str(context["image_time"])
        entries.append({**dict(r), "context": context})
    return {"format": 1, "count": len(entries), "overrides": entries}


def test_v1_import_gives_the_same_pins_as_the_migration(conn, images_dir, tmp_path):
    import json

    _legacy_db(conn, images_dir)
    v1 = tmp_path / "v1.json"
    v1.write_text(json.dumps(_v1_doc(conn)))
    annotate.migrate_overrides_to_pins(conn)
    migrated = _rows(conn)

    conn.execute("DELETE FROM register_override")
    conn.commit()
    assert annotate.import_overrides(conn, v1) == 3
    imported = _rows(conn)
    assert [r["product_id"] for r in imported] == [r["product_id"] for r in migrated]
    for a, b in zip(imported, migrated, strict=True):
        # a format-1 file predates the ORB stamps: it cannot carry them
        assert all(a[k] is None for k in annotate.ALIGN_STAMP_COLUMNS)
        for k in annotate.COLUMN_NAMES:
            if k in annotate.ALIGN_STAMP_COLUMNS:
                continue
            if isinstance(b[k], float):
                assert a[k] == pytest.approx(b[k], abs=1e-9), (b["product_id"], k)
            else:
                assert a[k] == b[k], (b["product_id"], k)


def test_v1_import_needs_the_base_context(conn, tmp_path):
    import json

    entry = {
        "product_id": "P0",
        "canvas_drow": 1.0,
        "canvas_dcol": 2.0,
        "rotation_delta_deg": 0.0,
        "scale_factor": 1.0,
        "auto_refined": 0,
        "e_at_flag": None,
        "delta_e_at_flag": None,
        "attribution_at_flag": None,
        "updated_at": "",
        "context": {"base_zoom": None},
    }
    path = tmp_path / "v1.json"
    path.write_text(json.dumps({"format": 1, "overrides": [entry]}))
    with pytest.raises(ValueError, match="P0"):
        annotate.import_overrides(conn, path)
    assert (
        conn.execute("SELECT name FROM sqlite_master WHERE name = 'register_override'").fetchone()
        is None
    )  # refused before anything was written


def test_import_rejects_an_unknown_format(conn, tmp_path):
    import json

    path = tmp_path / "x.json"
    path.write_text(json.dumps({"format": 99, "overrides": []}))
    with pytest.raises(ValueError, match="unknown format"):
        annotate.import_overrides(conn, path)


def test_marked_bad_file_round_trips_and_refuses_another_format(tmp_path):
    import json

    path = tmp_path / "marked_bad.json"
    assert annotate.load_marked_bad(path) == {}
    annotate.set_marked_bad(path, "B", True, {"frame": 2})
    annotate.set_marked_bad(path, "A", True, {"frame": 1})
    marks = annotate.load_marked_bad(path)
    assert list(marks) == ["A", "B"]  # kept sorted
    assert marks["B"]["frame"] == 2 and marks["B"]["marked_at"].startswith("20")
    annotate.set_marked_bad(path, "A", False)
    annotate.set_marked_bad(path, "nothing", False)  # clearing an absent mark is fine
    assert list(annotate.load_marked_bad(path)) == ["B"]
    assert not path.with_suffix(".tmp").exists()
    path.write_text(json.dumps({"format": 99, "marks": {}}))
    with pytest.raises(ValueError):
        annotate.load_marked_bad(path)


# --------------------------------------------------------------------------
# stale pins: a pin is absolute, so it goes stale when the frame before it moves


def _three_frames(conn, images_dir):
    _schema(conn)
    _frame(conn, images_dir, "F0", 0, status="seeded")
    _frame(conn, images_dir, "F1", 1)
    _frame(conn, images_dir, "F2", 2)
    conn.commit()


def test_placement_shift_px_measures_centre_rotation_and_zoom_in_canvas_px():
    from voyager_flyby.placement import Transform

    a = Transform(2.0, 0.0, 500.0, 500.0)
    assert annotate.placement_shift_px(a, a) == 0.0
    assert annotate.placement_shift_px(a, Transform(2.0, 0.0, 503.0, 504.0)) == pytest.approx(10.0)
    half = config.EXPORT_CANVAS_SIZE / 2.0
    turned = annotate.placement_shift_px(a, Transform(2.0, 1.0, 500.0, 500.0))
    assert turned == pytest.approx(half * math.radians(1.0))
    assert annotate.placement_shift_px(a, Transform(2.02, 0.0, 500.0, 500.0)) == pytest.approx(
        half * 0.01
    )


def test_a_save_records_the_frame_before_it_as_the_film_placed_it(conn, images_dir):
    _three_frames(conn, images_dir)
    _save_delta(conn, "F1", 10.0, 0.0)
    _save_delta(conn, "F2", 10.0, 0.0)
    row = annotate.get_override(conn, "F2")
    assert row["authored_prior_product_id"] == "F1"
    # the record is F1 where the film puts it, i.e. with its pin applied
    f1 = annotate.get_override(conn, "F1")
    assert f1["pin_center_row"] != pytest.approx(500.0)
    assert row["authored_prior_center_row"] == pytest.approx(f1["pin_center_row"])
    assert row["authored_prior_center_col"] == pytest.approx(f1["pin_center_col"])
    assert annotate.get_override(conn, "F1")["authored_prior_product_id"] == "F0"


def test_a_pin_goes_stale_when_the_frame_before_it_is_re_pinned(conn, images_dir):
    _three_frames(conn, images_dir)
    _save_delta(conn, "F1", 10.0, 0.0)
    _save_delta(conn, "F2", 10.0, 0.0)
    assert annotate.stale_pins(conn) == {}
    # re-saved where it was: nothing moved
    _save_delta(conn, "F1", 10.0, 0.0)
    assert annotate.stale_pins(conn) == {}
    _save_delta(conn, "F1", 30.0, 0.0)
    stale = annotate.stale_pins(conn)
    assert list(stale) == ["F2"]
    assert "moved 20 px" in stale["F2"]
    # re-checking F2 against F1's new place clears it
    _save_delta(conn, "F2", 30.0, 0.0)
    assert annotate.stale_pins(conn) == {}


def test_a_pin_goes_stale_when_an_unpinned_frame_before_it_moves_in_a_re_solve(conn, images_dir):
    _three_frames(conn, images_dir)
    _save_delta(conn, "F2", 0.0, 0.0)
    _position(conn, 1.0, 0.0, 1.0, "WHERE product_id = 'F1'")
    assert annotate.stale_pins(conn) == {}  # 1 px is within ANNOTATE_STALE_PIN_PX
    _position(conn, 5.0, 0.0, 1.0, "WHERE product_id = 'F1'")
    assert list(annotate.stale_pins(conn)) == ["F2"]


def test_a_pin_goes_stale_when_the_frame_before_it_is_now_another_frame(conn, images_dir):
    _three_frames(conn, images_dir)
    _save_delta(conn, "F2", 0.0, 0.0)
    conn.execute("UPDATE image_metadata SET is_used = 0 WHERE product_id = 'F1'")
    conn.commit()
    stale = annotate.stale_pins(conn)
    assert "lined up against F1; the frame before it is now F0" in stale["F2"]


def test_a_pin_on_the_first_frame_is_never_stale(conn, images_dir):
    _three_frames(conn, images_dir)
    _save_delta(conn, "F0", 25.0, 0.0)
    assert annotate.stale_pins(conn) == {}


def test_pins_without_a_record_go_by_save_time_and_the_orb_stamp(conn, images_dir):
    _three_frames(conn, images_dir)
    _save_pin(conn, "F1", 500.0, 500.0)  # _STAMPS has an ORB position stamp
    _save_pin(conn, "F2", 500.0, 500.0)
    assert annotate.stale_pins(conn) == {}
    conn.execute("UPDATE register_override SET updated_at = '2026-01-02' WHERE product_id = 'F1'")
    conn.execute("UPDATE register_override SET updated_at = '2026-01-01' WHERE product_id = 'F2'")
    conn.commit()
    assert annotate.stale_pins(conn) == {
        "F2": "the frame before it was re-pinned after this pin was saved"
    }
    _save_pin(conn, "F2", 500.0, 500.0, stamps={**_STAMPS, "authored_position_drow": None})
    assert "before the ORB solve" in annotate.stale_pins(conn)["F2"]


def test_review_group_lists_stale_pins_live_and_ahead_of_the_solves_kind(conn, images_dir):
    _schema(conn)
    _frame(conn, images_dir, "F0", 0, status="seeded")
    _frame(conn, images_dir, "F1", 1)
    _frame(conn, images_dir, "F2", 2, review_kind="pin_conflict")
    _frame(conn, images_dir, "F3", 3, review_kind="few_links")
    conn.commit()
    _save_delta(conn, "F2", 0.0, 0.0)
    assert annotate.review_group(conn, "stale_pin") == []
    _save_delta(conn, "F1", 8.0, 0.0)
    (row,) = annotate.review_group(conn, "stale_pin")
    assert (row["product_id"], row["has_override"]) == ("F2", False)
    everything = {g["product_id"]: g["review_kind"] for g in annotate.review_group(conn)}
    assert everything == {"F2": "stale_pin", "F3": "few_links"}
    # the solve's own list still shows it under its own kind
    assert [g["product_id"] for g in annotate.review_group(conn, "pin_conflict")] == ["F2"]
