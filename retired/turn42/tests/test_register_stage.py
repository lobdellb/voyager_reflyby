"""The `register` stage's own tests, retired with the stage in turn 42.

Moved verbatim from tests/test_register.py; they import
`voyager_flyby.stages.register`, which now lives in retired/turn42/src.
"""

import datetime as dt

import numpy as np
import pytest

from voyager_flyby import register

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
