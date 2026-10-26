"""Tests for `annotate.py`: the jump-correction tool's core logic, no Flask."""

import datetime as dt
import pickle

import numpy as np
import pytest

from voyager_flyby import annotate, config
from voyager_flyby.stages.cog import SCHEMA as COG_SCHEMA
from voyager_flyby.stages.ingest import SCHEMA as METADATA_SCHEMA
from voyager_flyby.stages.ingest import pickle_path
from voyager_flyby.stages.normalize import SCHEMA as NORM_SCHEMA
from voyager_flyby.stages.register import SCHEMA as REGISTER_SCHEMA
from voyager_flyby.stages.register_jump import SCHEMA as REGISTER_JUMP_SCHEMA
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


def test_save_and_get_override_round_trip(conn):
    annotate.save_override(
        conn,
        "P0",
        canvas_drow=5.0,
        canvas_dcol=-3.0,
        rotation_delta_deg=1.5,
        scale_factor=1.02,
        auto_refined=True,
        e_at_flag=100.0,
        delta_e_at_flag=50.0,
        attribution_at_flag="anchor",
    )
    row = annotate.get_override(conn, "P0")
    assert row["canvas_drow"] == 5.0
    assert row["canvas_dcol"] == -3.0
    assert row["rotation_delta_deg"] == 1.5
    assert row["scale_factor"] == pytest.approx(1.02)
    assert row["auto_refined"] == 1
    assert row["attribution_at_flag"] == "anchor"
    assert row["updated_at"] is not None


def test_get_override_is_none_when_absent(conn):
    assert annotate.get_override(conn, "NOPE") is None


def test_save_override_overwrites_not_accumulates(conn):
    annotate.save_override(
        conn,
        "P0",
        canvas_drow=5.0,
        canvas_dcol=0.0,
        rotation_delta_deg=0.0,
        scale_factor=1.0,
        auto_refined=False,
        e_at_flag=None,
        delta_e_at_flag=None,
        attribution_at_flag=None,
    )
    annotate.save_override(
        conn,
        "P0",
        canvas_drow=9.0,
        canvas_dcol=0.0,
        rotation_delta_deg=0.0,
        scale_factor=1.0,
        auto_refined=True,
        e_at_flag=None,
        delta_e_at_flag=None,
        attribution_at_flag=None,
    )
    assert annotate.get_override(conn, "P0")["canvas_drow"] == 9.0


def test_ensure_schema_rejects_a_stale_table(conn):
    conn.execute("CREATE TABLE register_override (product_id TEXT PRIMARY KEY, extra TEXT)")
    conn.commit()
    with pytest.raises(RuntimeError):
        annotate.ensure_schema(conn)


# --------------------------------------------------------------------------
# a full fixture: ranked_group / frame_context / auto_register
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
    image = np.full((1000, 1000), image_value, dtype=np.float32)
    if bright_at is not None:
        r, c = bright_at
        image[r - 15 : r + 15, c - 15 : c + 15] = 220.0
    with open(pickle_path(images_dir, pid), "wb") as f:
        pickle.dump(image, f, protocol=5)


def _schema(conn):
    conn.executescript(METADATA_SCHEMA)
    conn.executescript(NORM_SCHEMA)
    conn.executescript(SCALED_SCHEMA)
    conn.executescript(SCHEMA_GEOMETRY)
    conn.executescript(REGISTER_SCHEMA)
    conn.executescript(REGISTER_JUMP_SCHEMA)
    conn.executescript(COG_SCHEMA)


def test_ranked_group_slices_by_count_not_value(conn, images_dir):
    _schema(conn)
    # F0 is the chain seed (no delta_e); F1..F4 descending delta_e 400..100
    _frame(conn, images_dir, "F0", 0, status="seeded", e=0.0, delta_e=None)
    for i, de in enumerate([400.0, 300.0, 200.0, 100.0], start=1):
        _frame(conn, images_dir, f"F{i}", i, e=de, delta_e=de)
    conn.commit()

    group = annotate.ranked_group(conn, 0.0, 50.0)  # first half of the 4 ranked frames
    assert [g["product_id"] for g in group] == ["F1", "F2"]
    assert all(not g["has_override"] for g in group)


def test_ranked_group_marks_has_override(conn, images_dir):
    _schema(conn)
    _frame(conn, images_dir, "F0", 0, status="seeded", e=0.0, delta_e=None)
    _frame(conn, images_dir, "F1", 1, e=400.0, delta_e=400.0)
    conn.commit()
    annotate.save_override(
        conn,
        "F1",
        canvas_drow=1.0,
        canvas_dcol=0.0,
        rotation_delta_deg=0.0,
        scale_factor=1.0,
        auto_refined=False,
        e_at_flag=None,
        delta_e_at_flag=None,
        attribution_at_flag=None,
    )
    group = annotate.ranked_group(conn, 0.0, 100.0)
    assert group[0]["has_override"] is True


def test_frame_context_returns_prior_and_frame_number(conn, images_dir):
    _schema(conn)
    _frame(conn, images_dir, "F0", 0, status="seeded")
    _frame(conn, images_dir, "F1", 1, e=400.0, delta_e=400.0)
    conn.commit()
    ctx = annotate.frame_context(conn, "F1")
    assert ctx["frame_number"] == 1
    assert ctx["prior"]["product_id"] == "F0"
    assert ctx["current"]["product_id"] == "F1"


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


def test_export_import_overrides_round_trip(conn, images_dir, tmp_path):
    _schema(conn)
    _frame(conn, images_dir, "F0", 0, status="seeded", e=0.0, delta_e=None)
    _frame(conn, images_dir, "F1", 1, e=400.0, delta_e=400.0, zoom=2.0)
    conn.commit()
    annotate.save_override(
        conn,
        "F1",
        canvas_drow=-12.5,
        canvas_dcol=7.0,
        rotation_delta_deg=1.5,
        scale_factor=0.98,
        auto_refined=True,
        e_at_flag=400.0,
        delta_e_at_flag=390.0,
        attribution_at_flag="anchor",
    )
    path = tmp_path / "overrides.json"
    assert annotate.export_overrides(conn, path) == 1

    import json

    entry = json.loads(path.read_text())["overrides"][0]
    assert entry["context"]["prior_product_id"] == "F0"
    assert entry["context"]["frame_number"] == 1
    assert entry["context"]["base_zoom"] == 2.0

    before = dict(annotate.get_override(conn, "F1"))
    conn.execute("DELETE FROM register_override")
    conn.commit()
    assert annotate.import_overrides(conn, path) == 1
    assert dict(annotate.get_override(conn, "F1")) == before
