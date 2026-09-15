"""`LimbFitStage` end-to-end (turn 22, `turns/22/brief.md`).

In-memory DB + real pickled images on disk, mirroring `test_register.py`'s
`test_the_stage_runs_end_to_end` -- a smoke test that actually calls `run()`,
because `res.consistency_px`/`agreement` (`KI-10`) shipped unnoticed exactly
because nothing did.
"""

import datetime as dt
import pickle
import sqlite3

import numpy as np
import pytest

from voyager_flyby import db, limb_fit
from voyager_flyby.stages.ingest import SCHEMA as METADATA_SCHEMA
from voyager_flyby.stages.ingest import pickle_path
from voyager_flyby.stages.limb_fit import LimbFitStage
from voyager_flyby.stages.normalize import SCHEMA as NORM_SCHEMA
from voyager_flyby.stages.spice import SCHEMA_GEOMETRY as SPICE_SCHEMA

TRUE_ROW, TRUE_COL = 512.0, 488.0
A, B = 180.0, 150.0
POLE_PA_DEG = 35.0


def _conn():
    conn = sqlite3.connect(":memory:", detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    db.ensure_pipeline_state(conn)
    for schema in (METADATA_SCHEMA, SPICE_SCHEMA, NORM_SCHEMA):
        conn.executescript(schema)
    return conn


def _render_ellipse_image(center_row, center_col, a=A, b=B, pole_pa_deg=POLE_PA_DEG, size=1000):
    """A bright oblate disk on a dark background -- same shape as
    `test_limb_fit.py`'s helper, duplicated rather than shared (small,
    self-contained, no reason to couple the two test files)."""
    rows, cols = np.mgrid[0:size, 0:size].astype(np.float32)
    m1, m2 = limb_fit._pole_basis(pole_pa_deg)
    dcol = cols - center_col
    drow = rows - center_row
    s1 = dcol * m1[0] + drow * m1[1]
    s2 = dcol * m2[0] + drow * m2[1]
    inside = (s1 / a) ** 2 + (s2 / b) ** 2 <= 1.0
    return np.where(inside, 800.0, 20.0).astype(np.float32)


def _add(
    conn, images_dir, pid, image_time, center_row=TRUE_ROW, center_col=TRUE_COL, geometry=True
):
    conn.execute(
        "INSERT INTO image_metadata (product_id, image_time, instrument_name, is_used) "
        "VALUES (?, ?, 'IMAGING SCIENCE SUBSYSTEM - NARROW ANGLE', 1)",
        (pid, image_time),
    )
    conn.execute("INSERT INTO histogram_norm VALUES (?, 0.0, 1000.0)", (pid,))
    if geometry:
        conn.execute(
            "INSERT INTO spice_geometry (product_id, has_pointing, saturn_row, saturn_col, "
            "saturn_eq_radius_px, saturn_polar_radius_px, pole_pos_angle_deg, plate_scale_deg_px) "
            "VALUES (?, 1, ?, ?, ?, ?, ?, 0.0001)",
            (pid, center_row, center_col, A, B, POLE_PA_DEG),
        )
        image = _render_ellipse_image(center_row, center_col)
    else:
        conn.execute("INSERT INTO spice_geometry (product_id, has_pointing) VALUES (?, 0)", (pid,))
        image = np.full((1000, 1000), 20.0, dtype=np.float32)
    with open(pickle_path(images_dir, pid), "wb") as f:
        pickle.dump(image, f, protocol=5)
    conn.commit()


def test_the_stage_runs_end_to_end(images_dir):
    conn = _conn()
    _add(conn, images_dir, "LIMB00000_GEOMED", dt.datetime(1980, 9, 1, 0, 0, tzinfo=dt.UTC))
    _add(
        conn,
        images_dir,
        "LIMB00001_GEOMED",
        dt.datetime(1980, 9, 1, 0, 1, tzinfo=dt.UTC),
        center_row=TRUE_ROW + 20,
        center_col=TRUE_COL - 15,
    )

    LimbFitStage(images_dir=images_dir).run(conn)

    rows = {r["product_id"]: r for r in conn.execute("SELECT * FROM image_limb")}
    assert len(rows) == 2
    for pid, expected_row, expected_col in (
        ("LIMB00000_GEOMED", TRUE_ROW, TRUE_COL),
        ("LIMB00001_GEOMED", TRUE_ROW + 20, TRUE_COL - 15),
    ):
        r = rows[pid]
        assert r["status"] == "fit"
        assert r["fitted_row"] == pytest.approx(expected_row, abs=1.0)
        assert r["fitted_col"] == pytest.approx(expected_col, abs=1.0)
        assert r["n_used"] >= 8
        assert r["arc_coverage_deg"] > 350.0
        assert r["correction_px"] is not None
        assert r["residual_px"] is not None
        # a full, undistorted synthetic disk -- the observed pole angle
        # should land close to the true one, wrapped mod 180.
        assert r["rotation_residual_deg"] is not None
        assert abs(r["rotation_residual_deg"]) < 3.0


def test_a_frame_with_no_usable_spice_geometry_is_recorded_as_such(images_dir):
    conn = _conn()
    _add(
        conn,
        images_dir,
        "NOSPICE0_GEOMED",
        dt.datetime(1980, 9, 1, 0, 0, tzinfo=dt.UTC),
        geometry=False,
    )

    LimbFitStage(images_dir=images_dir).run(conn)

    r = conn.execute("SELECT * FROM image_limb WHERE product_id = 'NOSPICE0_GEOMED'").fetchone()
    assert r["status"] == "no_spice"
    assert r["fitted_row"] is None
    assert r["fitted_col"] is None
    assert r["n_used"] is None


def test_a_blank_frame_with_geometry_reports_insufficient_arc(images_dir):
    """Geometry exists (so it's not `no_spice`), but the disk isn't actually
    there -- e.g. a bad exposure. The fit must not fabricate a centre."""
    conn = _conn()
    pid = "BLANK0000_GEOMED"
    conn.execute(
        "INSERT INTO image_metadata (product_id, image_time, instrument_name, is_used) "
        "VALUES (?, ?, 'IMAGING SCIENCE SUBSYSTEM - NARROW ANGLE', 1)",
        (pid, dt.datetime(1980, 9, 1, 0, 0, tzinfo=dt.UTC)),
    )
    conn.execute("INSERT INTO histogram_norm VALUES (?, 0.0, 1000.0)", (pid,))
    conn.execute(
        "INSERT INTO spice_geometry (product_id, has_pointing, saturn_row, saturn_col, "
        "saturn_eq_radius_px, saturn_polar_radius_px, pole_pos_angle_deg, plate_scale_deg_px) "
        "VALUES (?, 1, ?, ?, ?, ?, ?, 0.0001)",
        (pid, TRUE_ROW, TRUE_COL, A, B, POLE_PA_DEG),
    )
    with open(pickle_path(images_dir, pid), "wb") as f:
        pickle.dump(np.full((1000, 1000), 20.0, dtype=np.float32), f, protocol=5)
    conn.commit()

    LimbFitStage(images_dir=images_dir).run(conn)

    r = conn.execute("SELECT * FROM image_limb WHERE product_id = ?", (pid,)).fetchone()
    assert r["status"] == "insufficient_arc"
    assert r["fitted_row"] is None


def test_resumability_skips_already_done_rows(images_dir):
    conn = _conn()
    _add(conn, images_dir, "RESUME000_GEOMED", dt.datetime(1980, 9, 1, 0, 0, tzinfo=dt.UTC))
    LimbFitStage(images_dir=images_dir).run(conn)
    first = dict(
        conn.execute("SELECT * FROM image_limb WHERE product_id = 'RESUME000_GEOMED'").fetchone()
    )

    _add(conn, images_dir, "RESUME001_GEOMED", dt.datetime(1980, 9, 1, 0, 1, tzinfo=dt.UTC))
    LimbFitStage(images_dir=images_dir).run(conn)

    rows = {r["product_id"] for r in conn.execute("SELECT product_id FROM image_limb")}
    assert rows == {"RESUME000_GEOMED", "RESUME001_GEOMED"}
    second = dict(
        conn.execute("SELECT * FROM image_limb WHERE product_id = 'RESUME000_GEOMED'").fetchone()
    )
    assert first == second, "a resumed run must not recompute an already-done row"
