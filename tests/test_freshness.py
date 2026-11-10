"""Stale inputs are loud (turn 35 brief §5, plan §5): config fingerprints and
auto-dirty, consumed-input stamps, the expensive gate, `freshness`, and the
two `KI-45` replays."""

import datetime as dt
import hashlib
import pickle
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pytest
from orb_fresh import run_alignment
from PIL import Image

from voyager_flyby import config, db, pipeline
from voyager_flyby.export import StaleInputs, input_problems, run_export
from voyager_flyby.placement import FrameSequence

NA = config.INSTRUMENT_NA


# --------------------------------------------------------------------------
# fake stages: the mechanism in isolation
# --------------------------------------------------------------------------


class FakeStage(pipeline.Stage):
    """Processes a fixed input list, skipping done work, logging what it does.

    Its config keys are given, not scanned (the scan has its own tests).
    """

    def __init__(self, name, depends_on, inputs, log, keys=(), expensive=False, **attrs):
        self.name = name
        self.depends_on = depends_on
        self.inputs = inputs
        self.log = log
        self.keys = set(keys)
        self.expensive = expensive
        for k, v in attrs.items():
            setattr(self, k, v)

    def config_keys(self):
        return set(self.keys)

    def pending(self, conn):
        return set(self.inputs) - db.done_ids(conn, self.name)

    def run(self, conn):
        done = db.done_ids(conn, self.name)
        for pid in self.inputs:
            if pid in done:
                continue
            self.log.append((self.name, pid))
            db.mark_done(conn, self.name, pid)
        conn.commit()


@pytest.fixture
def fake():
    log = []
    inputs = ["P1", "P2", "P3"]
    stages = {
        "a": FakeStage("a", (), inputs, log, keys={"SCALE_Z_NA_CUT"}),
        "b": FakeStage("b", ("a",), inputs, log, keys={"REGISTER_DRAG_HALFLIFE_S"}),
        "c": FakeStage("c", ("b",), inputs, log),
    }
    return stages, log


def test_bootstrap_records_a_baseline_and_dirties_nothing(conn, fake, capsys):
    stages, log = fake
    pipeline.run_with_deps(conn, "c", stages=stages)
    log.clear()
    # first sight recorded every stage's fingerprint ...
    assert db.recorded_config(conn, "a") == pipeline.config_fingerprint(stages["a"])
    assert "recorded config baseline" in capsys.readouterr().out
    # ... and a second run neither dirties nor redoes anything
    pipeline.run_with_deps(conn, "c", stages=stages)
    assert log == []
    assert "dirtied" not in capsys.readouterr().out


def test_bootstrap_on_a_populated_database_does_not_dirty(conn, fake):
    """Q11: a stage first seen with its work already done keeps it."""
    stages, log = fake
    for name in stages:
        for pid in stages[name].inputs:
            db.mark_done(conn, name, pid)
    conn.commit()
    pipeline.run_with_deps(conn, "c", stages=stages)
    assert log == []


def test_a_config_change_dirties_with_cascade_and_names_the_key(conn, fake, capsys, monkeypatch):
    stages, log = fake
    pipeline.run_with_deps(conn, "c", stages=stages)
    log.clear()
    capsys.readouterr()
    old = config.REGISTER_DRAG_HALFLIFE_S
    monkeypatch.setattr(config, "REGISTER_DRAG_HALFLIFE_S", old * 2)
    pipeline.run_with_deps(conn, "c", stages=stages)
    out = capsys.readouterr().out
    assert (
        f"b: dirtied because REGISTER_DRAG_HALFLIFE_S changed {old!r} → {old * 2!r} (cascade: c)"
        in out
    )
    assert sorted(log) == sorted([(s, p) for s in ("b", "c") for p in ("P1", "P2", "P3")])
    assert db.recorded_config(conn, "b")["REGISTER_DRAG_HALFLIFE_S"] == repr(old * 2)


def test_the_new_fingerprint_is_recorded_at_dirty_time(conn, fake, capsys, monkeypatch):
    """An interrupted re-run must not re-dirty rows it already redid: the
    fingerprint is recorded in the same transaction as the dirty, not when the
    stage finishes."""
    stages, log = fake
    pipeline.run_with_deps(conn, "c", stages=stages)
    log.clear()
    monkeypatch.setattr(config, "SCALE_Z_NA_CUT", config.SCALE_Z_NA_CUT + 0.01)

    class Interrupted(Exception):
        pass

    def die_after_one(conn_):
        db.mark_done(conn_, "a", "P1")
        conn_.commit()
        raise Interrupted

    stages["a"].run = die_after_one
    with pytest.raises(Interrupted):
        pipeline.run_with_deps(conn, "c", stages=stages)
    del stages["a"].run  # back to the class's run; the config change stays
    capsys.readouterr()

    pipeline.run_with_deps(conn, "c", stages=stages)
    assert "dirtied because" not in capsys.readouterr().out
    assert ("a", "P1") not in log, "the row redone before the interruption was redone again"
    assert ("a", "P2") in log and ("a", "P3") in log


def test_a_version_bump_dirties_the_stage(conn, fake, capsys):
    stages, log = fake
    pipeline.run_with_deps(conn, "c", stages=stages)
    log.clear()
    capsys.readouterr()
    stages["b"].VERSION = 2
    pipeline.run_with_deps(conn, "c", stages=stages)
    assert "b: dirtied because __VERSION__ changed 1 → 2 (cascade: c)" in capsys.readouterr().out
    assert {s for s, _ in log} == {"b", "c"}


def test_an_expensive_stage_with_pending_work_needs_confirmation(conn, fake):
    stages, log = fake
    stages["b"].expensive = True
    stages["b"].cost = "an age"
    with pytest.raises(pipeline.NeedsConfirmation) as e:
        pipeline.run_with_deps(conn, "c", stages=stages)
    assert e.value.stages == ["b"]
    msg = str(e.value)
    assert msg.startswith("b: 3 item(s) pending (never run). This is an expensive stage (~an age).")
    assert "Re-run with --yes to start it." in msg
    assert log == [], "the gate must fire before anything runs, upstream cheap stages included"

    pipeline.run_with_deps(conn, "c", stages=stages, yes=True)
    assert {s for s, _ in log} == {"a", "b", "c"}


def test_an_expensive_stage_with_nothing_pending_runs_without_yes(conn, fake):
    stages, log = fake
    pipeline.run_with_deps(conn, "c", stages=stages)
    stages["b"].expensive = True
    log.clear()
    pipeline.run_with_deps(conn, "c", stages=stages)  # must not raise
    assert log == []


def test_a_dirtied_expensive_stage_says_why(conn, fake, monkeypatch):
    stages, _ = fake
    pipeline.run_with_deps(conn, "c", stages=stages)
    stages["b"].expensive = True
    monkeypatch.setattr(config, "SCALE_Z_NA_CUT", config.SCALE_Z_NA_CUT + 0.01)
    with pytest.raises(pipeline.NeedsConfirmation) as e:
        pipeline.run_with_deps(conn, "c", stages=stages)
    assert "b: 3 item(s) pending (cascade from a's config change)" in str(e.value)


def test_run_all_hits_the_expensive_gate(conn, fake):
    stages, log = fake
    stages["c"].expensive = True
    with pytest.raises(pipeline.NeedsConfirmation) as e:
        pipeline.run_all(conn, stages=stages)
    assert e.value.stages == ["c"]
    assert log == []
    pipeline.run_all(conn, stages=stages, yes=True)
    assert len(log) == 9


# --------------------------------------------------------------------------
# stamps
# --------------------------------------------------------------------------


def _stamped(conn, values, stamps, nulls=()):
    """`up(product_id, v)` and `down(product_id, v_used)`; `stamps` maps pid -> v_used."""
    conn.execute("CREATE TABLE up (product_id TEXT PRIMARY KEY, v REAL)")
    conn.execute("CREATE TABLE down (product_id TEXT PRIMARY KEY, v_used REAL)")
    for pid, v in values.items():
        conn.execute("INSERT INTO up VALUES (?, ?)", (pid, v))
        conn.execute(
            "INSERT INTO down VALUES (?, ?)", (pid, None if pid in nulls else stamps.get(pid, v))
        )
    conn.commit()


@pytest.fixture
def stamped(fake):
    stages, log = fake
    stages["b"].table = "down"
    stages["b"].stamps = {"v_used": ("up", "v")}
    return stages, log


def test_matching_stamps_are_fresh(conn, stamped):
    stages, _ = stamped
    _stamped(conn, {"P1": 1.0, "P2": 2.0, "P3": 3.0}, {})
    assert pipeline.stamp_report(conn, stages["b"]) == (set(), [])


def test_a_mismatched_or_null_stamp_is_stale(conn, stamped):
    stages, _ = stamped
    _stamped(conn, {"P1": 1.0, "P2": 2.0, "P3": 3.0}, {"P2": 2.0 + 1e-6}, nulls={"P3"})
    ids, reasons = pipeline.stamp_report(conn, stages["b"])
    assert ids == {"P2", "P3"}
    assert reasons == ["v_used ≠ up.v on 1 frame(s)", "v_used: 1 frame(s) have no stamp"]


def test_a_difference_within_tolerance_is_not_stale(conn, stamped):
    stages, _ = stamped
    _stamped(conn, {"P1": 1.0, "P2": 2.0, "P3": 3.0}, {"P2": 2.0 + 1e-12})
    assert pipeline.stamp_report(conn, stages["b"])[0] == set()


def test_a_stamp_column_not_added_yet_reads_as_null_without_altering_the_table(conn, stamped):
    stages, _ = stamped
    stages["b"].stamps = {"v_new": ("up", "v")}
    _stamped(conn, {"P1": 1.0, "P2": 2.0, "P3": 3.0}, {})
    ids, reasons = pipeline.stamp_report(conn, stages["b"])
    assert ids == {"P1", "P2", "P3"}
    assert reasons == ["v_new: 3 frame(s) have no stamp (column not added yet)"]
    assert "v_new" not in db.table_columns(conn, "down")


def test_stale_stamps_dirty_those_rows_and_cascade_by_product(conn, stamped, capsys):
    stages, log = stamped
    _stamped(conn, {"P1": 1.0, "P2": 2.0, "P3": 3.0}, {})
    pipeline.run_with_deps(conn, "c", stages=stages)
    log.clear()
    conn.execute("UPDATE up SET v = 20.0 WHERE product_id = 'P2'")  # behind the pipeline's back
    conn.commit()
    pipeline.run_with_deps(conn, "c", stages=stages)
    assert sorted(log) == [("b", "P2"), ("c", "P2")]
    assert "b: 1 row(s) have stale stamps: v_used ≠ up.v on 1 frame(s)" in capsys.readouterr().out


def test_a_chained_stage_is_dirtied_from_the_earliest_stale_frame_to_the_end(
    conn, stamped, monkeypatch
):
    stages, log = stamped
    stages["b"].chained = True
    stages["b"].inputs = stages["c"].inputs = ["P1", "P2", "P3", "P4"]
    monkeypatch.setattr(pipeline, "film_ids", lambda conn: ["P1", "P2", "P3", "P4"])
    _stamped(conn, {"P1": 1.0, "P2": 2.0, "P3": 3.0, "P4": 4.0}, {})
    pipeline.run_with_deps(conn, "c", stages=stages)
    log.clear()
    conn.execute("UPDATE up SET v = 20.0 WHERE product_id = 'P2'")
    conn.commit()
    pipeline.run_with_deps(conn, "c", stages=stages)
    assert sorted(p for s, p in log if s == "b") == ["P2", "P3", "P4"], "not before, all after"


# --------------------------------------------------------------------------
# freshness and the read-only report
# --------------------------------------------------------------------------


def test_freshness_reports_config_stamp_and_pending(conn, stamped, monkeypatch):
    stages, _ = stamped
    _stamped(conn, {"P1": 1.0, "P2": 2.0, "P3": 3.0}, {"P1": 9.0})
    pipeline.reconcile_config(conn, list(stages), stages)
    monkeypatch.setattr(config, "SCALE_Z_NA_CUT", 0.5)
    got = {(s.stage, s.kind) for s in pipeline.freshness(conn, stages=stages)}
    assert got == {
        ("a", "config"),
        ("a", "pending"),
        ("b", "stamp"),
        ("b", "pending"),
        ("c", "pending"),
    }


def _md5(path: Path) -> str:
    return hashlib.md5(path.read_bytes()).hexdigest()


def test_freshness_never_writes(tmp_path, stamped, monkeypatch):
    stages, _ = stamped
    path = tmp_path / "f.sqlite"
    conn = db.connect(path)
    _stamped(conn, {"P1": 1.0, "P2": 2.0, "P3": 3.0}, {"P1": 9.0})
    pipeline.reconcile_config(conn, list(stages), stages)
    conn.close()
    monkeypatch.setattr(config, "SCALE_Z_NA_CUT", 0.5)  # a config change: still no write
    before = _md5(path)
    ro = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    ro.row_factory = sqlite3.Row
    assert pipeline.freshness(ro, stages=stages)  # it has things to say ...
    ro.close()
    assert _md5(path) == before  # ... and says them without touching the file


# --------------------------------------------------------------------------
# db helpers
# --------------------------------------------------------------------------


def test_ensure_columns_appends_only_what_is_missing(conn):
    conn.execute("CREATE TABLE t (product_id TEXT PRIMARY KEY, a REAL)")
    assert db.ensure_columns(conn, "t", {"a": "REAL", "s1": "REAL", "s2": "REAL"}) == ["s1", "s2"]
    assert db.table_columns(conn, "t") == ["product_id", "a", "s1", "s2"]
    db.assert_schema(conn, "t", "product_id, a, s1, s2")
    assert db.ensure_columns(conn, "t", {"s1": "REAL"}) == []
    assert db.ensure_columns(conn, "missing", {"s1": "REAL"}) == []


# --------------------------------------------------------------------------
# the KI-45 replays: real stages over a fixture film
# --------------------------------------------------------------------------

PIDS = [f"KI45F{i}_GEOMED" for i in range(4)]


@pytest.fixture
def film(tmp_path):
    """Four narrow-angle September frames carried through every stage up to
    `register_jump`, recorded done and correctly stamped -- a fresh pipeline."""
    from voyager_flyby.stages.cog import SCHEMA as COG_SCHEMA
    from voyager_flyby.stages.ingest import SCHEMA as METADATA_SCHEMA
    from voyager_flyby.stages.ingest import pickle_path
    from voyager_flyby.stages.normalize import SCHEMA as NORM_SCHEMA
    from voyager_flyby.stages.register import SCHEMA as REGISTER_SCHEMA
    from voyager_flyby.stages.register_jump import SCHEMA as JUMP_SCHEMA
    from voyager_flyby.stages.saturn_centered_scaled import SCHEMA as SCALED_SCHEMA
    from voyager_flyby.stages.spice import SCHEMA_GEOMETRY as SPICE_SCHEMA

    conn = db.connect(tmp_path / "film.sqlite")
    for schema in (
        METADATA_SCHEMA,
        SPICE_SCHEMA,
        SCALED_SCHEMA,
        COG_SCHEMA,
        NORM_SCHEMA,
        REGISTER_SCHEMA,
        JUMP_SCHEMA,
    ):
        conn.executescript(schema)
    images = tmp_path / "images"
    images.mkdir()
    zoom = 1.5
    for i, pid in enumerate(PIDS):
        img = np.full((1000, 1000), 10.0, dtype=np.float32)
        img[470:530, 470:530] = 200.0
        with open(pickle_path(images, pid), "wb") as f:
            pickle.dump(img, f, protocol=5)
        conn.execute(
            "INSERT INTO image_metadata (product_id, image_time, instrument_name, filter_name, "
            "is_used) VALUES (?, ?, ?, 'CLEAR', 1)",
            (pid, dt.datetime(1980, 9, 1, i, tzinfo=dt.UTC), NA),
        )
        conn.execute(
            "INSERT INTO spice_geometry (product_id, has_pointing, saturn_row, saturn_col, "
            "saturn_eq_radius_px, plate_scale_deg_px, pole_pos_angle_deg) "
            "VALUES (?, 1, 500.0, 500.0, 60.0, ?, 45.0)",
            (pid, config.PLATE_SCALE_NA),
        )
        conn.execute(
            "INSERT INTO saturn_centered_scaled (product_id, regime, centering, zoom, "
            "rotation_deg, center_row, center_col) VALUES (?, 'A', 'saturn', ?, 5.0, 500.0, 500.0)",
            (pid, zoom),
        )
        conn.execute("INSERT INTO histogram_norm VALUES (?, 0.0, 255.0)", (pid,))
        conn.execute(
            "INSERT INTO image_cog (product_id, cog_row, cog_col) VALUES (?, 500.0, 500.0)", (pid,)
        )
        conn.execute(
            "INSERT INTO register (product_id, drow, dcol, canvas_drow, canvas_dcol, zoom_used, "
            "chain_id, status, in_base_center_row, in_base_center_col) "
            "VALUES (?, 2.0, 0.0, ?, 0.0, ?, 1, ?, 500.0, 500.0)",
            (pid, 2.0 * zoom, zoom, "seeded" if i == 0 else "chained"),
        )
        conn.execute(
            "INSERT INTO register_jump (product_id, e, attribution, in_register_canvas_drow, "
            "in_register_canvas_dcol, in_base_zoom) VALUES (?, 3.0, 'n/a', ?, 0.0, ?)",
            (pid, 2.0 * zoom, zoom),
        )
        for stage in (
            "ingest",
            "qc",
            "spice",
            "normalize",
            "cog",
            "saturn_centered_scaled",
            "register",
            "register_jump",
        ):
            db.mark_done(conn, stage, pid)
    conn.commit()
    run_alignment(conn, images)  # turn 40: the film's geometry is the ORB stages'
    stages = pipeline.registry()
    stages["ingest"].images_dir = images  # its pending() checks for the pickles
    yield conn, stages, images
    conn.close()


def test_the_fixture_film_is_fresh(film):
    conn, stages, _ = film
    for last in ("register_jump", "orb_solve"):
        order = pipeline.dependency_order(stages, last)
        pipeline.reconcile_config(conn, order, stages)
        assert pipeline.freshness(conn, order, stages) == []


def test_ki45_replay_a_schedule_edit_dirties_and_gates_register(film, monkeypatch, capsys):
    """Turn 21 moved CAMERA_SWITCH_START, which is also SCALE_REGIME_B_START
    (the `cut1` scale anchor), and nothing noticed. Now: the base is dirtied
    naming the key, `register` becomes pending through the cascade, and
    `register_jump`'s task stops at the gate instead of starting a 46-minute run.
    """
    conn, stages, _ = film
    order = pipeline.dependency_order(stages, "register_jump")
    pipeline.reconcile_config(conn, order, stages)  # the baseline, as a first run records it
    capsys.readouterr()

    moved = dt.datetime(1980, 11, 1, tzinfo=dt.UTC)
    old = config.SCALE_REGIME_B_START
    monkeypatch.setattr(config, "CAMERA_SWITCH_START", moved)  # both, as the alias does
    monkeypatch.setattr(config, "SCALE_REGIME_B_START", moved)

    with pytest.raises(pipeline.NeedsConfirmation) as e:
        pipeline.run_with_deps(conn, "register_jump", stages=stages)
    out = capsys.readouterr().out
    assert "saturn_centered_scaled: dirtied because" in out
    assert f"SCALE_REGIME_B_START changed {old!r} → {moved!r}" in out
    assert "register" in e.value.stages
    assert "register: 4 item(s) pending" in str(e.value)
    assert stages["register"].pending(conn) == set(PIDS)
    # nothing ran: the register rows are the stale ones, untouched
    assert conn.execute("SELECT COUNT(*) FROM register").fetchone()[0] == 4

    # recorded at dirty time, so asking again re-dirties nothing
    with pytest.raises(pipeline.NeedsConfirmation):
        pipeline.run_with_deps(conn, "register_jump", stages=stages)
    assert "dirtied because" not in capsys.readouterr().out


def test_ki45_replay_a_base_rewritten_behind_the_pipeline_is_refused(film, tmp_path):
    """Turn 23 recomputed the base table without rebuilding `register`. Now:
    `register`'s zoom stamp no longer matches, `freshness` says so, and so does
    `orb_features`' (the film's geometry since turn 40): the export refuses, and
    `--allow-stale` renders with `stale.txt` and the banner."""
    conn, stages, images = film
    kwargs = dict(conn=conn, images_dir=images, run_ffmpeg=False, dwell_sequence=[])
    assert input_problems(conn, FrameSequence.load(conn), ["saturn_stabilized"]) == []

    conn.execute("UPDATE saturn_centered_scaled SET zoom = zoom * 1.12")
    conn.commit()

    stale = [s for s in pipeline.freshness(conn, ["register"], stages) if s.kind == "stamp"]
    assert len(stale) == 1
    assert "zoom_used ≠ saturn_centered_scaled.zoom on 4 frame(s)" in stale[0].reason
    assert set(stale[0].product_ids) == set(PIDS)

    with pytest.raises(StaleInputs, match="in_base_zoom ≠ saturn_centered_scaled.zoom"):
        run_export("saturn_stabilized", output_root=tmp_path / "refused", **kwargs)
    assert not (tmp_path / "refused").exists(), "a refused export must write nothing"

    out = run_export(
        "saturn_stabilized", output_root=tmp_path / "stale", allow_stale=True, **kwargs
    )
    assert "in_base_zoom ≠ saturn_centered_scaled.zoom" in (out / "stale.txt").read_text()
    assert (out / "override_review.txt").read_text() == ""
    pngs = sorted((out / "images").iterdir())
    assert len(pngs) == 4
    for png in pngs:  # the banner's colour, in the caption block, on every frame
        a = np.asarray(Image.open(png).convert("RGB"))[:120, :400]
        assert (np.all(a == config.TRIAGE_FLAG_COLOR, axis=-1)).sum() > 50, png.name


def test_a_fresh_export_writes_no_stale_file_but_always_the_review(film, tmp_path):
    conn, _, images = film
    out = run_export(
        "saturn_stabilized",
        conn=conn,
        images_dir=images,
        output_root=tmp_path / "ok",
        run_ffmpeg=False,
        dwell_sequence=[],
        annotate=False,
    )
    assert not (out / "stale.txt").exists()
    assert (out / "override_review.txt").exists()
    assert Image.open(sorted((out / "images").iterdir())[0]).mode == "L", "no banner, no caption"


def test_an_export_refuses_a_frame_with_no_position_row(film, tmp_path):
    conn, _, images = film
    conn.execute("DELETE FROM orb_solve WHERE product_id = ?", (PIDS[2],))
    conn.commit()
    problems = input_problems(conn, FrameSequence.load(conn), ["saturn_stabilized"])
    assert any("have no orb_solve (position) row" in p and PIDS[2] in p for p in problems)
    # the basic recipe does not read the geometry, so it is not refused for it
    assert input_problems(conn, FrameSequence.load(conn), ["basic"]) == []


def test_a_saved_pin_makes_the_export_refuse_until_orb_solve_reruns(film, tmp_path):
    """The loop of turn 40: save a pin, `inv orb-solve`, export. A pin saved and
    not yet solved is refused, not silently rendered against a stale solve."""
    from voyager_flyby import annotate

    conn, stages, images = film
    assert input_problems(conn, FrameSequence.load(conn), ["saturn_stabilized"]) == []
    annotate.save_from_delta(
        conn,
        PIDS[1],
        canvas_drow=12.0,
        canvas_dcol=-4.0,
        rotation_delta_deg=0.0,
        scale_factor=1.0,
        auto_refined=False,
        e_at_flag=None,
        delta_e_at_flag=None,
        attribution_at_flag=None,
    )
    problems = input_problems(conn, FrameSequence.load(conn), ["saturn_stabilized"])
    assert any("orb_solve: its inputs have changed since it ran" in p for p in problems)
    assert not any(p.startswith("orb_links") for p in problems), (
        "a translation pin re-votes nothing"
    )
    run_alignment(conn, images)  # `inv orb-solve`: the ORB stages, only orb_solve pending
    assert input_problems(conn, FrameSequence.load(conn), ["saturn_stabilized"]) == []
    # the pin pulls its linked neighbours with it
    row = conn.execute(
        "SELECT pinned, canvas_drow FROM orb_solve WHERE product_id = ?", (PIDS[1],)
    ).fetchone()
    assert row["pinned"] == 1


def test_register_stage_stamps_are_the_upstream_columns(film):
    _, stages, _ = film
    assert stages["register"].stamps == {
        "zoom_used": ("saturn_centered_scaled", "zoom"),
        "in_base_center_row": ("saturn_centered_scaled", "center_row"),
        "in_base_center_col": ("saturn_centered_scaled", "center_col"),
    }
    assert stages["register"].expensive and stages["register"].chained


def test_backfill_register_state(film):
    from voyager_flyby.stages.register import backfill_state

    conn, _, _ = film
    conn.execute("DELETE FROM pipeline_state WHERE stage = 'register'")
    conn.execute("UPDATE register SET status = NULL WHERE product_id = ?", (PIDS[3],))
    db.mark_done(conn, "limb_fit", PIDS[0])
    conn.commit()
    assert backfill_state(conn) == {"register_rows_inserted": 3, "limb_fit_rows_deleted": 1}
    assert db.done_ids(conn, "register") == set(PIDS[:3])
    assert backfill_state(conn) == {"register_rows_inserted": 0, "limb_fit_rows_deleted": 0}


def test_the_status_task_is_read_only(film, capsys):
    """`inv status` must never dirty or record anything -- not even a baseline."""
    conn, _, _ = film
    path = Path(conn.execute("PRAGMA database_list").fetchone()[2])
    conn.execute("UPDATE saturn_centered_scaled SET zoom = zoom * 1.12")  # something to report
    conn.commit()
    conn.close()
    before = _md5(path)

    sys.path.insert(0, str(config.REPO_ROOT))
    try:
        from invoke import Context

        import tasks

        tasks.status(Context(), db=str(path))
    finally:
        sys.path.remove(str(config.REPO_ROOT))
    out = capsys.readouterr().out
    assert "zoom_used ≠ saturn_centered_scaled.zoom on 4 frame(s)" in out
    assert "no config baseline yet" in out
    assert _md5(path) == before
