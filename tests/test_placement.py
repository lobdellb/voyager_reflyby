"""placement.py: the composer, the frame sequence, and the snapshot/diff tools (turn 35)."""

import subprocess
import sys
from datetime import UTC, datetime

import numpy as np
import pytest
from test_export import _add  # the export tests' frame builder, reused

from voyager_flyby import annotate, config, export
from voyager_flyby.annotate import LEGACY_SCHEMA as LEGACY_OVERRIDE_SCHEMA
from voyager_flyby.export import effective_geometry, select_frames
from voyager_flyby.placement import (
    LAYER_ORDER,
    FrameSequence,
    LegacyOverrideTable,
    Pin,
    Transform,
    compose,
    delta_from_pin,
    diff,
    format_diff,
    has_differences,
    load_base,
    load_pins,
    pin_from_delta,
    pin_from_row,
    select_camera,
    snapshot,
)
from voyager_flyby.stages.ingest import SCHEMA as METADATA_SCHEMA
from voyager_flyby.stages.normalize import SCHEMA as NORM_SCHEMA
from voyager_flyby.stages.register import SCHEMA as REG_SCHEMA
from voyager_flyby.stages.saturn_centered_scaled import SCHEMA as SCALED_SCHEMA
from voyager_flyby.stages.spice import SCHEMA_GEOMETRY as SPICE_SCHEMA

# --------------------------------------------------------------------------
# compose
# --------------------------------------------------------------------------

# Frame 4223, C3455607_GEOMED, from data/cache/golden/geometry_pre_refactor.json
# (brief §2's worked example, at full precision), taken before the `KI-45`
# re-run: its `register` values and canvas delta are the ones the pin was
# authored against, not what the database holds today.
EX_BASE = Transform(4.445842071961403, 19.82687996631439, 499.5, 499.5)
EX_DROW, EX_DCOL = 46.21352730782301, -9.238618658113332
EX_OVERRIDE = {
    "canvas_drow": 10.0,
    "canvas_dcol": 10.0,
    "rotation_delta_deg": -2.5,
    "scale_factor": 1.0080240320159999,
}
EX_AFTER_REGISTER = (545.713527307823, 490.26138134188665)
EX_FINAL = Transform(4.481515651084901, 17.32687996631439, 547.9628199813228, 492.5106740153865)


def _ex_delta():
    return (EX_DROW * EX_BASE.zoom, EX_DCOL * EX_BASE.zoom)


def _ex_pin():
    after = compose(EX_BASE, _ex_delta(), None, upto="position")
    return pin_from_delta(after, **EX_OVERRIDE)


def test_worked_example_reproduces_the_golden_final():
    got = compose(EX_BASE, _ex_delta(), _ex_pin())
    for field in Transform._fields:
        assert getattr(got, field) == pytest.approx(getattr(EX_FINAL, field), abs=1e-9), field
    # and the brief's rounded table
    assert got.center_row == pytest.approx(547.9628, abs=1e-4)
    assert got.center_col == pytest.approx(492.5107, abs=1e-4)
    assert got.rotation_deg == pytest.approx(17.3269, abs=1e-4)
    assert got.zoom == pytest.approx(4.48152, abs=1e-5)


def test_each_upto_level():
    base = compose(EX_BASE, _ex_delta(), _ex_pin(), upto="base")
    assert base == EX_BASE

    after = compose(EX_BASE, _ex_delta(), _ex_pin(), upto="position")
    assert after.zoom == EX_BASE.zoom and after.rotation_deg == EX_BASE.rotation_deg
    assert after.center_row == pytest.approx(EX_AFTER_REGISTER[0], abs=1e-9)
    assert after.center_col == pytest.approx(EX_AFTER_REGISTER[1], abs=1e-9)

    final = compose(EX_BASE, _ex_delta(), _ex_pin(), upto="override")
    assert final == compose(EX_BASE, _ex_delta(), _ex_pin())  # "override" is the default
    assert final != after


def test_missing_layers_are_no_ops():
    assert compose(EX_BASE, None, None) == EX_BASE
    assert compose(EX_BASE, None, None, upto="position") == EX_BASE


def test_pin_replaces_the_centre_whatever_register_says():
    pin = Pin(600.0, 400.0, 0.0, 1.0)
    for delta in (None, (0.0, 0.0), (500.0, -300.0), (-1e4, 1e4)):
        got = compose(EX_BASE, delta, pin)
        assert (got.center_row, got.center_col) == (600.0, 400.0)
        assert got.zoom == EX_BASE.zoom and got.rotation_deg == EX_BASE.rotation_deg


def test_rotation_and_scale_deltas_apply_about_the_pinned_centre():
    pin = Pin(600.0, 400.0, -3.0, 1.25)
    got = compose(EX_BASE, (50.0, 50.0), pin)
    assert (got.center_row, got.center_col) == (600.0, 400.0)  # centre does not move
    assert got.rotation_deg == pytest.approx(EX_BASE.rotation_deg - 3.0, abs=1e-12)
    assert got.zoom == pytest.approx(EX_BASE.zoom * 1.25, abs=1e-12)


def test_null_rotation_passes_through_unless_a_pin_applies():
    base = Transform(2.0, None, 500.0, 500.0)
    assert compose(base, (10.0, 0.0), None).rotation_deg is None
    assert compose(base, None, Pin(1.0, 2.0, 1.5, 1.0)).rotation_deg == 1.5


@pytest.mark.parametrize("upto", ["", "pin", "registered", "final"])
def test_unknown_upto_raises(upto):
    with pytest.raises(ValueError, match="unknown layer"):
        compose(EX_BASE, None, None, upto=upto)


def test_layer_order_is_base_rotation_position_override():
    assert LAYER_ORDER == ("base", "rotation", "position", "override")


def test_rotation_layer_adds_the_correction_before_the_position():
    got = compose(EX_BASE, (10.0, 0.0), None, upto="rotation", rotation_delta=-2.5)
    assert got.rotation_deg == pytest.approx(EX_BASE.rotation_deg - 2.5)
    assert (got.center_row, got.center_col) == (EX_BASE.center_row, EX_BASE.center_col)
    got = compose(EX_BASE, (10.0, 0.0), None, upto="position", rotation_delta=-2.5)
    assert got.center_row == pytest.approx(EX_BASE.center_row + 10.0 / EX_BASE.zoom)
    assert compose(EX_BASE, None, None, upto="base", rotation_delta=-2.5) == EX_BASE


def test_a_pin_that_sets_a_rotation_replaces_the_correction():
    """Seven pins set a rotation by hand inside the episode the correction now
    measures; adding the two would count it twice (turn 40)."""
    set_rot = Pin(600.0, 400.0, -3.0, 1.0)
    got = compose(EX_BASE, None, set_rot, rotation_delta=-2.8)
    assert got.rotation_deg == pytest.approx(EX_BASE.rotation_deg - 3.0)
    keeps = Pin(600.0, 400.0, 0.0, 1.0)
    got = compose(EX_BASE, None, keeps, rotation_delta=-2.8)
    assert got.rotation_deg == pytest.approx(EX_BASE.rotation_deg - 2.8)
    below_tol = Pin(600.0, 400.0, config.PIN_ROTATION_TOL_DEG / 2, 1.0)
    got = compose(EX_BASE, None, below_tol, rotation_delta=-2.8)
    assert got.rotation_deg == pytest.approx(EX_BASE.rotation_deg - 2.8)


def test_effective_rotation_is_composes_rule():
    from voyager_flyby.placement import effective_rotation

    for pin in (None, Pin(1, 2, 0.0, 1.0), Pin(1, 2, -2.5, 1.0)):
        for fix in (None, 0.0, 1.7):
            want = compose(EX_BASE, None, pin, rotation_delta=fix).rotation_deg
            assert effective_rotation(EX_BASE.rotation_deg, fix, pin) == pytest.approx(want)


def test_film_source_reads_the_rotation_fix_and_orb_solve(layered):
    """`source="film"` (the default) places frames by rotation_fix and orb_solve, not
    register; `source="register"` is the film before turn 40."""
    layered.execute(
        "CREATE TABLE rotation_fix (product_id TEXT PRIMARY KEY, applied_delta_deg REAL)"
    )
    layered.execute(
        "CREATE TABLE orb_solve (product_id TEXT PRIMARY KEY, canvas_drow REAL, canvas_dcol REAL)"
    )
    layered.execute("INSERT INTO rotation_fix VALUES ('APPNULDR_GEOMED', -2.0)")
    layered.execute("INSERT INTO orb_solve VALUES ('APPNULDR_GEOMED', 30.0, -6.0)")
    film = FrameSequence.load(layered)
    old = FrameSequence.load(layered, source="register")
    pid = "APPNULDR_GEOMED"
    base = film.transform(pid, upto="base")
    assert film.rotation_delta(pid) == -2.0 and old.rotation_delta(pid) is None
    assert film.position_delta(pid) == (30.0, -6.0)
    got = film.transform(pid, upto="position")
    assert got.rotation_deg == pytest.approx((base.rotation_deg or 0.0) - 2.0)
    assert got.center_row == pytest.approx(base.center_row + 30.0 / base.zoom)
    assert old.transform(pid, upto="position").rotation_deg == base.rotation_deg
    with pytest.raises(ValueError, match="unknown source"):
        FrameSequence.load(layered, source="orb")


def _legacy_effective_geometry(base_row, override_row) -> dict:
    """`export.effective_geometry` exactly as it was before turn 35, verbatim.

    Kept as the reference: the real one is now a wrapper over
    `pin_from_delta` + `compose`, so comparing `compose` against it would prove
    nothing.
    """
    zoom = base_row["zoom"] or 1.0
    center_row = base_row["center_row"]
    center_col = base_row["center_col"]
    rotation_deg = base_row["rotation_deg"] or 0.0
    if override_row is not None:
        canvas_drow = override_row["canvas_drow"] or 0.0
        canvas_dcol = override_row["canvas_dcol"] or 0.0
        center_row = center_row + canvas_drow / max(zoom, 1e-6)
        center_col = center_col + canvas_dcol / max(zoom, 1e-6)
        rotation_deg = rotation_deg + (override_row["rotation_delta_deg"] or 0.0)
        scale_factor = override_row["scale_factor"]
        zoom = zoom * (scale_factor if scale_factor is not None else 1.0)
    return {
        "center_row": center_row,
        "center_col": center_col,
        "zoom": zoom,
        "rotation_deg": rotation_deg,
    }


def _random_case(rng):
    base = Transform(
        float(rng.uniform(0.3, 6.0)),
        float(rng.uniform(-60.0, 60.0)),
        float(rng.uniform(-2000.0, 3000.0)),
        float(rng.uniform(-2000.0, 3000.0)),
    )
    delta = (float(rng.uniform(-900.0, 900.0)), float(rng.uniform(-900.0, 900.0)))
    override = {
        "canvas_drow": float(rng.uniform(-900.0, 900.0)),
        "canvas_dcol": float(rng.uniform(-900.0, 900.0)),
        "rotation_delta_deg": float(rng.uniform(-5.0, 5.0)),
        "scale_factor": float(rng.uniform(0.8, 1.2)),
    }
    # NULL columns read as "no change" in both formulas
    for k in override:
        if rng.random() < 0.15:
            override[k] = None
    return base, delta, override


def test_effective_geometry_wrapper_is_bit_identical_to_the_old_formula():
    """`export.effective_geometry` is now `pin_from_delta` + `compose`; the
    annotation tool's previews depend on it giving exactly what it gave
    before, NULL rotation/zoom handling included."""
    rng = np.random.default_rng(352)
    for _ in range(500):
        base, _, override = _random_case(rng)
        row = base._asdict()
        if rng.random() < 0.1:
            row["rotation_deg"] = None
        if rng.random() < 0.05:
            row["zoom"] = None
        for ov in (override, None):
            assert effective_geometry(row, ov) == _legacy_effective_geometry(row, ov)


def test_compose_agrees_with_the_old_effective_geometry_over_a_random_grid():
    """The "one formula" proof: `compose` (through the adapter's
    `pin_from_delta`) must give what the pre-refactor `effective_geometry`
    gave the film for every base, register delta and delta-form override."""
    rng = np.random.default_rng(35)
    for _ in range(500):
        base = Transform(
            float(rng.uniform(0.3, 6.0)),
            float(rng.uniform(-60.0, 60.0)),
            float(rng.uniform(-2000.0, 3000.0)),
            float(rng.uniform(-2000.0, 3000.0)),
        )
        delta = (float(rng.uniform(-900.0, 900.0)), float(rng.uniform(-900.0, 900.0)))
        after = compose(base, delta, None, upto="position")
        base_row = after._asdict()  # what select_frames returned: register folded
        override = {
            "canvas_drow": float(rng.uniform(-900.0, 900.0)),
            "canvas_dcol": float(rng.uniform(-900.0, 900.0)),
            "rotation_delta_deg": float(rng.uniform(-5.0, 5.0)),
            "scale_factor": float(rng.uniform(0.8, 1.2)),
        }
        # NULL columns read as "no change" in both formulas
        for k in override:
            if rng.random() < 0.15:
                override[k] = None
        # Since turn 40 a pin rotation under PIN_ROTATION_TOL_DEG counts as not set
        # (it keeps the rotation correction); with no correction that is a change of
        # under 0.01 deg, so the old formula is compared only where it is set.
        rot = override["rotation_delta_deg"]
        if rot is not None and abs(rot) < config.PIN_ROTATION_TOL_DEG:
            override["rotation_delta_deg"] = 0.0

        want = _legacy_effective_geometry(base_row, override)
        got = compose(base, delta, pin_from_delta(after, **override))
        for field in Transform._fields:
            assert getattr(got, field) == pytest.approx(want[field], abs=1e-9), field

        want_plain = _legacy_effective_geometry(base_row, None)
        got_plain = compose(base, delta, None)
        for field in Transform._fields:
            assert getattr(got_plain, field) == pytest.approx(want_plain[field], abs=1e-9)


# --------------------------------------------------------------------------
# FrameSequence vs the pre-refactor select_frames
# --------------------------------------------------------------------------


def _legacy_select_frames(conn, limit=None, since=None, until=None):
    """`export.select_frames` exactly as it was before turn 35, verbatim.

    Kept here as the reference: `export.select_frames` is now a wrapper over
    `FrameSequence`, so comparing the two alone would prove nothing.
    """
    tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    joins, columns = (
        "",
        ["product_id", "image_time", "instrument_name", "filter_name", "p01", "p99"],
    )
    if "spice_geometry" in tables:
        joins += " LEFT JOIN spice_geometry USING (product_id)"
        columns += [
            "saturn_col",
            "saturn_row",
            "has_pointing",
            "saturn_eq_radius_px",
            "saturn_polar_radius_px",
            "pole_pos_angle_deg",
        ]
    if "saturn_centered_scaled" in tables:
        joins += " LEFT JOIN saturn_centered_scaled USING (product_id)"
        centre = ["center_row", "center_col"]
        if "register" in tables:
            joins += " LEFT JOIN register USING (product_id)"
            centre = [
                "center_row + COALESCE(register.drow, 0.0) AS center_row",
                "center_col + COALESCE(register.dcol, 0.0) AS center_col",
            ]
        columns += ["zoom", "paste_row", "paste_col", *centre, "centering", "rotation_deg"]
    rows = conn.execute(
        f"""
        SELECT {", ".join(columns)}
        FROM image_metadata LEFT JOIN histogram_norm USING (product_id){joins}
        WHERE is_used = 1
        ORDER BY image_time ASC, product_id ASC
        """
    ).fetchall()
    if not rows:
        raise RuntimeError("nothing to export: no is_used images")

    selected, unnormalized = [], []
    for row in rows:
        if row["image_time"] is None:
            raise RuntimeError(f"{row['product_id']}: is_used image has no image_time")
        if row["instrument_name"] not in (config.INSTRUMENT_NA, config.INSTRUMENT_WA):
            continue
        if row["filter_name"] in config.EXPORT_EXCLUDED_FILTERS:
            continue
        if since and row["image_time"].strftime("%Y-%m-%d") < since:
            continue
        if until and row["image_time"].strftime("%Y-%m-%d") >= until:
            continue
        if config.DWELL_WINDOW_START < row["image_time"] < config.DWELL_WINDOW_END:
            continue
        if select_camera(row["image_time"], row["instrument_name"]):
            if row["p01"] is None or row["p99"] is None:
                unnormalized.append(row["product_id"])
            selected.append(row)
    if unnormalized:
        raise RuntimeError(
            f"{len(unnormalized)} frame(s) in the film have no histogram_norm row, "
            f"e.g. {unnormalized[:5]}. Run `inv normalize` (these would previously "
            "have been dropped from the video without a word)."
        )
    return selected[:limit] if limit else selected


NA, WA = config.INSTRUMENT_NA, config.INSTRUMENT_WA


def _t(*args):
    return datetime(*args, tzinfo=UTC)


# pid, time, instrument, filter, scaled row?, rotation, register (drow, dcol) | None
FRAMES = [
    ("APPROACH_GEOMED", _t(1980, 10, 1), NA, "CLEAR", True, 5.0, (12.5, -3.25)),
    ("APPWIDE0_GEOMED", _t(1980, 10, 1, 1), WA, "CLEAR", True, 5.0, (1.0, 1.0)),  # camera
    ("APPNOREG_GEOMED", _t(1980, 10, 1, 2), NA, "CLEAR", True, 6.0, None),  # no register row
    ("APPNOSCL_GEOMED", _t(1980, 10, 1, 3), NA, "CLEAR", False, None, None),  # no base
    ("APPNULRT_GEOMED", _t(1980, 10, 1, 4), NA, "CLEAR", True, None, (2.0, 7.0)),  # NULL rot
    ("APPNULDR_GEOMED", _t(1980, 10, 1, 5), NA, "CLEAR", True, 1.0, ("null", "null")),
    ("APPVIOLT_GEOMED", _t(1980, 10, 2), NA, "VIOLET", True, 2.0, (-40.0, 33.0)),
    ("CLOSEIN0_GEOMED", _t(1980, 11, 12), WA, "CLEAR", True, -12.0, (100.0, -50.0)),
    ("CLOSENA0_GEOMED", _t(1980, 11, 12, 1), NA, "CLEAR", True, 0.0, (0.0, 0.0)),  # camera
    ("CLOSECH4_GEOMED", _t(1980, 11, 12, 2), WA, "CH4_JS", True, 0.0, (0.0, 0.0)),  # filter
    ("INDWELL0_GEOMED", _t(1980, 11, 13), WA, "CLEAR", True, 0.0, (0.0, 0.0)),  # dwell cut
    ("DEPART00_GEOMED", _t(1980, 12, 5), NA, "CLEAR", True, 30.0, (7.0, 8.0)),
    ("DEPART01_GEOMED", _t(1980, 12, 5, 1), NA, None, True, 31.0, (-7.0, -8.0)),  # NULL filter
]

# Delta-form (pre-turn-35) overrides, written to the legacy table and migrated
# to pins by the fixture -- so every test below also runs on migrated data.
# product_id -> (canvas_drow, canvas_dcol, rotation_delta_deg, scale_factor)
OVERRIDES = {
    "APPROACH_GEOMED": (10.0, -20.0, -2.5, 1.008),
    "APPNOREG_GEOMED": (5.0, 5.0, None, None),
    "DEPART00_GEOMED": (None, 30.0, 0.0, 1.0),
}
# A pin on a frame with no base: stored directly after the migration (which
# refuses to pin a delta with no centre under it), never applied.
NO_BASE_PIN = ("APPNOSCL_GEOMED", 99.0, 99.0, 9.0, 2.0)

ZOOM = {"A": 0.75, "B": 2.5}


@pytest.fixture
def layered(conn, images_dir):
    """Every layer table, with the gaps the old LEFT JOINs had to survive."""
    for schema in (
        METADATA_SCHEMA,
        NORM_SCHEMA,
        SPICE_SCHEMA,
        SCALED_SCHEMA,
        REG_SCHEMA,
        LEGACY_OVERRIDE_SCHEMA,
    ):
        conn.execute(schema)
    for i, (pid, t, inst, filt, scaled, rot, reg) in enumerate(FRAMES):
        _add(conn, images_dir, pid, t, inst, filter_name=filt)
        conn.execute(
            "INSERT INTO spice_geometry (product_id, has_pointing, saturn_row, saturn_col, "
            "saturn_eq_radius_px, saturn_polar_radius_px, pole_pos_angle_deg) "
            "VALUES (?, 1, ?, ?, 80.0, 72.0, 10.0)",
            (pid, 480.0 + i, 510.0 - i),
        )
        if scaled:
            zoom = ZOOM["B"] if inst == WA else ZOOM["A"]
            conn.execute(
                "INSERT INTO saturn_centered_scaled (product_id, regime, zoom, paste_row, "
                "paste_col, centering, rotation_deg, center_row, center_col) "
                "VALUES (?, 'A', ?, ?, ?, 'saturn', ?, ?, ?)",
                (pid, zoom, 100 + i, 200 + i, rot, 480.0 + i, 510.0 - i),
            )
        if reg is not None:
            drow, dcol = (None, None) if reg == ("null", "null") else reg
            z = ZOOM["B"] if inst == WA else ZOOM["A"]
            conn.execute(
                "INSERT INTO register (product_id, drow, dcol, canvas_drow, canvas_dcol, "
                "status) VALUES (?, ?, ?, ?, ?, 'chained')",
                (
                    pid,
                    drow,
                    dcol,
                    None if drow is None else drow * z,
                    None if dcol is None else dcol * z,
                ),
            )
    for pid, (cdr, cdc, rot, scale) in OVERRIDES.items():
        conn.execute(
            "INSERT INTO register_override (product_id, canvas_drow, canvas_dcol, "
            "rotation_delta_deg, scale_factor, updated_at) VALUES (?, ?, ?, ?, ?, '')",
            (pid, cdr, cdc, rot, scale),
        )
    conn.commit()
    assert annotate.migrate_overrides_to_pins(conn)["status"] == "migrated"
    pid, row, col, rot, scale = NO_BASE_PIN
    conn.execute(
        "INSERT INTO register_override (product_id, pin_center_row, pin_center_col, "
        "rotation_delta_deg, scale_factor) VALUES (?, ?, ?, ?, ?)",
        (pid, row, col, rot, scale),
    )
    conn.commit()
    return conn


EXPECTED_FILM = [
    "APPROACH_GEOMED",
    "APPNOREG_GEOMED",
    "APPNOSCL_GEOMED",
    "APPNULRT_GEOMED",
    "APPNULDR_GEOMED",
    "APPVIOLT_GEOMED",
    "CLOSEIN0_GEOMED",
    "DEPART00_GEOMED",
    "DEPART01_GEOMED",
]

GEOMETRY = set(Transform._fields)


def _assert_rows_match(got, want):
    assert [r["product_id"] for r in got] == [r["product_id"] for r in want]
    for g, w in zip(got, want, strict=True):
        assert list(g.keys()) == list(w.keys())
        for k in w.keys():
            if k in GEOMETRY and w[k] is not None and g[k] is not None:
                assert g[k] == pytest.approx(w[k], abs=1e-9), (w["product_id"], k)
            else:
                assert g[k] == w[k], (w["product_id"], k)


SELECTIONS = [
    {},
    {"limit": 3},
    {"since": "1980-10-02"},
    {"until": "1980-11-01"},
    {"since": "1980-10-01", "until": "1980-12-05"},
]


@pytest.mark.parametrize("kwargs", SELECTIONS)
def test_frame_sequence_matches_the_old_select_frames(layered, kwargs):
    want = _legacy_select_frames(layered, **kwargs)
    seq = FrameSequence.load(layered, source="register", **kwargs)
    _assert_rows_match([seq.row(pid, upto="position") for pid in seq], want)
    if not kwargs:
        assert list(seq) == EXPECTED_FILM


@pytest.mark.parametrize("kwargs", SELECTIONS)
def test_select_frames_wrapper_matches_the_old_select_frames(layered, kwargs):
    _assert_rows_match(select_frames(layered, **kwargs), _legacy_select_frames(layered, **kwargs))


def test_rows_carry_base_geometry_and_row_composes_it(layered):
    seq = FrameSequence.load(layered, source="register")
    raw = {r["product_id"]: r for r in layered.execute("SELECT * FROM saturn_centered_scaled")}
    for r in seq.rows:
        pid = r["product_id"]
        if pid in raw:
            assert r["center_row"] == raw[pid]["center_row"]  # not register-folded
            assert r["center_col"] == raw[pid]["center_col"]


def test_register_adapter_reads_the_canvas_columns(layered):
    """The stage measures in canvas px; a 1e9 in the source-px columns would be
    unmissable if the adapter still read them."""
    layered.execute("UPDATE register SET drow = 1e9, dcol = 1e9")
    seq = FrameSequence.load(layered, source="register")
    assert seq.position_delta("APPROACH_GEOMED") == pytest.approx((12.5 * 0.75, -3.25 * 0.75))
    assert seq.position_delta("APPNULDR_GEOMED") == (0.0, 0.0)
    assert seq.position_delta("APPNOREG_GEOMED") is None


def test_override_rows_compose_like_run_export_did(layered):
    """`row(upto="override")` is what run_export rendered: the old
    select_frames row, adjusted by the old `effective_geometry`."""
    seq = FrameSequence.load(layered, source="register")
    legacy = {r["product_id"]: r for r in _legacy_select_frames(layered)}
    keys = ("canvas_drow", "canvas_dcol", "rotation_delta_deg", "scale_factor")
    overrides = {pid: dict(zip(keys, v, strict=True)) for pid, v in OVERRIDES.items()}
    for pid in seq:
        got = seq.row(pid, upto="override")
        old = legacy[pid]
        if pid in overrides and old["zoom"] is not None:
            want = {**dict(old), **_legacy_effective_geometry(old, overrides[pid])}
            assert seq.pin(pid) is not None
        else:
            want = dict(old)
        for k in GEOMETRY:
            if want[k] is None:
                assert got[k] is None
            else:
                assert got[k] == pytest.approx(want[k], abs=1e-9), (pid, k)


def test_load_pins_is_a_direct_read_of_the_pin_columns(layered):
    """After the migration the reader needs neither base centre nor
    `register`: the stored pin is the centre. Rewriting `register` and the
    base centre does not change a single pin."""
    rows = {r["product_id"]: r for r in layered.execute("SELECT * FROM register_override")}
    before = load_pins(layered, load_base(layered))
    assert set(before) == set(OVERRIDES)  # the no-base pin is left out
    for pid, pin in before.items():
        assert pin == pin_from_row(rows[pid])
    layered.execute("UPDATE register SET drow = drow + 100.0")
    layered.execute("UPDATE saturn_centered_scaled SET center_row = center_row - 50.0")
    layered.commit()
    assert load_pins(layered, load_base(layered)) == before


def test_the_legacy_table_is_refused_not_misread(conn, images_dir):
    conn.execute(METADATA_SCHEMA)
    conn.execute(NORM_SCHEMA)
    conn.execute(LEGACY_OVERRIDE_SCHEMA)
    _add(conn, images_dir, "ONLY0000_GEOMED", _t(1980, 10, 1), NA)
    conn.commit()
    with pytest.raises(LegacyOverrideTable, match="inv migrate-overrides"):
        load_pins(conn, {})
    with pytest.raises(LegacyOverrideTable, match="inv migrate-overrides"):
        FrameSequence.load(conn)


def test_pin_from_row_reads_null_deltas_as_no_change():
    row = {
        "pin_center_row": 1.5,
        "pin_center_col": -2.0,
        "rotation_delta_deg": None,
        "scale_factor": None,
    }
    assert pin_from_row(row) == Pin(1.5, -2.0, 0.0, 1.0)


def test_delta_from_pin_inverts_pin_from_delta():
    rng = np.random.default_rng(353)
    for _ in range(200):
        base, _, override = _random_case(rng)
        pin = pin_from_delta(base, override["canvas_drow"], override["canvas_dcol"])
        drow, dcol = delta_from_pin(base, pin)
        assert drow == pytest.approx(override["canvas_drow"] or 0.0, abs=1e-9)
        assert dcol == pytest.approx(override["canvas_dcol"] or 0.0, abs=1e-9)


def test_override_review_on_the_migrated_fixture(layered):
    """Freshly migrated overrides are stamped with today's base, so none needs
    review -- except the pin on a film frame with no base, which cannot be
    applied at all and must not vanish silently."""
    seq = FrameSequence.load(layered, source="register")
    assert seq.override_review() == [
        ("APPNOSCL_GEOMED", "no base geometry: the override cannot be applied")
    ]
    layered.execute(
        "UPDATE saturn_centered_scaled SET rotation_deg = rotation_deg + 1.0, zoom = zoom * 1.1"
    )
    layered.commit()
    review = dict(FrameSequence.load(layered, source="register").override_review())
    # APPROACH has rotation and scale deltas; APPNOREG / DEPART00 are pure translation pins
    assert set(review) == {"APPROACH_GEOMED", "APPNOSCL_GEOMED"}
    assert "rotation delta" in review["APPROACH_GEOMED"]
    assert "scale factor" in review["APPROACH_GEOMED"]


def test_frame_without_a_base_has_no_transform_and_no_pin(layered):
    seq = FrameSequence.load(layered, source="register")
    assert seq.transform("APPNOSCL_GEOMED") is None
    assert seq.pin("APPNOSCL_GEOMED") is None
    row = seq.row("APPNOSCL_GEOMED")
    assert row["zoom"] is None and row["center_row"] is None


def test_frame_sequence_raises_like_select_frames(conn, images_dir, layered):
    layered.execute("DELETE FROM histogram_norm WHERE product_id = 'CLOSEIN0_GEOMED'")
    layered.commit()
    with pytest.raises(RuntimeError, match="no histogram_norm row"):
        FrameSequence.load(layered, source="register")
    # an unnormalized frame the film drops anyway does not block it
    layered.execute("INSERT INTO histogram_norm VALUES ('CLOSEIN0_GEOMED', 0.0, 100.0)")
    layered.execute("DELETE FROM histogram_norm WHERE product_id = 'APPWIDE0_GEOMED'")
    layered.commit()
    assert list(FrameSequence.load(layered, source="register")) == EXPECTED_FILM


def test_nothing_to_export(conn):
    conn.execute(METADATA_SCHEMA)
    conn.execute(NORM_SCHEMA)
    with pytest.raises(RuntimeError, match="nothing to export"):
        FrameSequence.load(conn)


def test_without_layer_tables_rows_are_metadata_only(conn, images_dir):
    conn.execute(METADATA_SCHEMA)
    conn.execute(NORM_SCHEMA)
    _add(conn, images_dir, "ONLY0000_GEOMED", _t(1980, 10, 1), NA)
    conn.commit()
    seq = FrameSequence.load(conn)
    assert seq.transform("ONLY0000_GEOMED") is None
    _assert_rows_match([seq.row(p) for p in seq], _legacy_select_frames(conn))


def test_index_and_window(layered):
    seq = FrameSequence.load(layered, source="register")
    assert len(seq) == len(EXPECTED_FILM)
    assert seq.index("APPROACH_GEOMED") == 0
    assert seq.index("NOT_A_FRAME") is None
    assert seq.index("APPWIDE0_GEOMED") is None  # in the DB, not in the film
    assert "CLOSEIN0_GEOMED" in seq and "APPWIDE0_GEOMED" not in seq

    def ids(rows):
        return [r["product_id"] for r in rows]

    assert ids(seq.window("APPROACH_GEOMED", before=3, after=1)) == EXPECTED_FILM[:2]
    assert ids(seq.window("DEPART01_GEOMED", before=1, after=5)) == EXPECTED_FILM[-2:]
    assert ids(seq.window("APPNULDR_GEOMED", before=2, after=2)) == EXPECTED_FILM[2:7]
    assert ids(seq.window("APPNULDR_GEOMED")) == ["APPNULDR_GEOMED"]

    # window rows are composed at the requested layer
    [w] = seq.window("APPROACH_GEOMED", upto="base")
    assert w == seq.row("APPROACH_GEOMED", upto="base")
    [w] = seq.window("APPROACH_GEOMED")
    assert w == seq.row("APPROACH_GEOMED", upto="override")


def test_lookups_of_a_frame_outside_the_sequence_raise(layered):
    seq = FrameSequence.load(layered, source="register")
    for call in (seq.transform, seq.row, seq.window, seq.pin):
        with pytest.raises(KeyError):
            call("APPWIDE0_GEOMED")
    with pytest.raises(ValueError, match="unknown layer"):
        seq.transform("APPROACH_GEOMED", upto="nope")


def test_export_reexports_select_camera():
    assert export.select_camera is select_camera


def test_placement_does_not_import_export():
    """The point of the module boundary: `register` reads its frames from
    here, so `placement` reaching `export` would bring the cycle back."""
    code = (
        "import sys, voyager_flyby.placement; "
        "print(sorted(m for m in sys.modules if m.startswith('voyager_flyby')))"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert "voyager_flyby.export" not in out.stdout
    assert "voyager_flyby.placement" in out.stdout


def test_no_stage_imports_export():
    """The other half of the boundary (turn 35 phase 2): no pipeline stage
    imports `export`, not even inside a function -- the `register` stage used
    to, for `select_frames`, and that is what let an export-only config key
    reach `register`'s dependency set."""
    import ast
    from pathlib import Path

    import voyager_flyby.stages as stages_pkg

    offenders = []
    for path in sorted(Path(stages_pkg.__file__).parent.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                names = {a.name for a in node.names}
                if mod == "voyager_flyby.export" or (mod == "voyager_flyby" and "export" in names):
                    offenders.append(f"{path.name}:{node.lineno}")
            elif isinstance(node, ast.Import):
                if any(a.name == "voyager_flyby.export" for a in node.names):
                    offenders.append(f"{path.name}:{node.lineno}")
    assert offenders == []


# --------------------------------------------------------------------------
# snapshot / diff
# --------------------------------------------------------------------------

GOLDEN_KEYS = {
    "frame",
    "product_id",
    "image_time",
    "centering",
    "base",
    "register",
    "after_position",
    "override",
    "final",
}


def test_snapshot_record_shape(layered):
    snap = snapshot(layered)
    assert [r["product_id"] for r in snap] == EXPECTED_FILM
    assert [r["frame"] for r in snap] == list(range(len(EXPECTED_FILM)))
    for r in snap:
        assert set(r) == GOLDEN_KEYS
        for layer in ("after_position", "final"):
            assert set(r[layer]) == GEOMETRY
    by = {r["product_id"]: r for r in snap}
    assert set(by["APPROACH_GEOMED"]["base"]) == GEOMETRY
    assert by["APPNOSCL_GEOMED"]["base"] is None
    assert by["APPNOREG_GEOMED"]["register"] is None
    assert set(by["APPROACH_GEOMED"]["register"]) == {
        "drow",
        "dcol",
        "canvas_drow",
        "canvas_dcol",
        "status",
        "chain_id",
    }
    assert set(by["APPROACH_GEOMED"]["override"]) == set(Pin._fields)
    assert by["APPNULRT_GEOMED"]["override"] is None
    # final centre of a pinned frame is the pin
    ov = by["APPROACH_GEOMED"]["override"]
    assert by["APPROACH_GEOMED"]["final"]["center_row"] == ov["center_row"]
    assert by["APPROACH_GEOMED"]["image_time"] == str(_t(1980, 10, 1))


def test_diff_of_identical_snapshots_is_empty(layered):
    snap = snapshot(layered)
    report = diff(snap, snap)
    assert not has_differences(report)
    assert "RESULT: no differences" in format_diff(report)


def test_diff_reports_a_planted_change_and_only_in_one_frames(layered):
    a = snapshot(layered)
    b = [dict(r) for r in a]
    b[3] = {**b[3], "final": {**b[3]["final"], "center_col": b[3]["final"]["center_col"] + 0.5}}
    b[1] = {**b[1], "after_position": {**b[1]["after_position"], "zoom": None}}
    dropped = b.pop(0)["product_id"]
    b.append({**b[0], "product_id": "EXTRA000_GEOMED"})

    report = diff(a, b)
    assert has_differences(report)
    assert report["only_in_a"] == [dropped]
    assert report["only_in_b"] == ["EXTRA000_GEOMED"]
    assert report["reordered"] == 0
    changed = report["fields"]["final.center_col"]
    assert changed["count"] == 1
    assert changed["largest"][0]["product_id"] == a[3]["product_id"]
    assert changed["largest"][0]["abs_change"] == pytest.approx(0.5)
    assert report["fields"]["after_position.zoom"]["count"] == 1  # number -> NULL counts
    assert sum(f["count"] for f in report["fields"].values()) == 2
    text = format_diff(report, "golden", "new")
    assert "only in golden: 1" in text and "RESULT: differences found" in text


def test_diff_respects_tolerance_and_reports_reordering(layered):
    a = snapshot(layered)
    b = [dict(r) for r in a]
    b[1] = {**b[1], "base": {**b[1]["base"], "zoom": b[1]["base"]["zoom"] + 1e-9}}
    assert not has_differences(diff(a, b, tol=1e-6))
    assert has_differences(diff(a, b, tol=1e-12))
    swapped = [a[1], a[0], *a[2:]]
    report = diff(a, swapped)
    assert report["reordered"] == 2 and has_differences(report)
