"""`SaturnCenteredScaledStage` rotation carry-forward (turn 23, `KI-36`).

Synthetic in-memory DB, not the real cache -- unlike
`test_saturn_centered_scaled.py`, which needs the populated archive and is
marked `integration`. This is fast on purpose: the behaviour under test is a
small piece of sequencing logic in the stage's own loop, not the schedule
maths (covered fixture-free in `test_scale_schedule.py`).
"""

import datetime as dt
import sqlite3

from voyager_flyby import config, db
from voyager_flyby.stages.ingest import SCHEMA as METADATA_SCHEMA
from voyager_flyby.stages.saturn_centered_scaled import SaturnCenteredScaledStage
from voyager_flyby.stages.spice import SCHEMA_GEOMETRY

# Comfortably inside config.DEGRADED_POINTING_WINDOWS (1980-10-29 .. 11-01).
DEGRADED_A = dt.datetime(1980, 10, 30, 0, 0, tzinfo=dt.UTC)
DEGRADED_B = dt.datetime(1980, 10, 30, 6, 0, tzinfo=dt.UTC)
BEFORE = dt.datetime(1980, 10, 28, 0, 0, tzinfo=dt.UTC)
AFTER = dt.datetime(1980, 11, 2, 0, 0, tzinfo=dt.UTC)


def _conn():
    conn = sqlite3.connect(":memory:", detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    db.ensure_pipeline_state(conn)
    conn.executescript(METADATA_SCHEMA)
    conn.executescript(SCHEMA_GEOMETRY)
    return conn


def _add(conn, pid, image_time, pole_pos_angle_deg):
    """A frame with ordinary, well-inside-the-frame geometry -- the pixel
    contradiction gate never fires (`disc_misses_frame` is False), so
    `centering` is decided purely by `image_time`, no pickle needed."""
    conn.execute(
        "INSERT INTO image_metadata (product_id, image_time, instrument_name, is_used) "
        "VALUES (?, ?, 'IMAGING SCIENCE SUBSYSTEM - WIDE ANGLE', 1)",
        (pid, image_time),
    )
    conn.execute(
        "INSERT INTO spice_geometry (product_id, has_pointing, saturn_row, saturn_col, "
        "saturn_eq_radius_px, plate_scale_deg_px, pole_pos_angle_deg) "
        "VALUES (?, 1, 500.0, 500.0, 60.0, 0.0001, ?)",
        (pid, pole_pos_angle_deg),
    )
    conn.commit()


def _rotation(conn, pid):
    return conn.execute(
        "SELECT rotation_deg, centering FROM saturn_centered_scaled WHERE product_id = ?", (pid,)
    ).fetchone()


def test_carry_forward_is_the_default():
    """Turn 23 (`KI-36`): adopted after a labeled-frame-range comparison
    render confirmed it fixes the KI-16 `contradicted` clusters cleanly. Pinned
    so a change to it is deliberate, not accidental."""
    assert config.SCALE_ROTATION_CARRY_FORWARD is True


def test_carry_forward_disabled_zeros_rotation_in_the_degraded_window(monkeypatch):
    """The pre-turn-23 behaviour, still reachable by explicitly turning the
    flag off -- `rotation_for` itself is unchanged and still tested at 0.0."""
    monkeypatch.setattr(config, "SCALE_ROTATION_CARRY_FORWARD", False)

    conn = _conn()
    _add(conn, "GOOD_BEFORE", BEFORE, 40.0)
    _add(conn, "DEGRADED_A", DEGRADED_A, 40.0)
    _add(conn, "DEGRADED_B", DEGRADED_B, 40.0)
    _add(conn, "GOOD_AFTER", AFTER, 40.0)

    SaturnCenteredScaledStage().run(conn)

    before = _rotation(conn, "GOOD_BEFORE")
    assert before["centering"] == "saturn"
    assert before["rotation_deg"] != 0.0, "fixture must produce a nonzero target to be meaningful"

    for pid in ("DEGRADED_A", "DEGRADED_B"):
        r = _rotation(conn, pid)
        assert r["centering"] == "source"
        assert r["rotation_deg"] == 0.0


def test_carry_forward_on_holds_the_last_trusted_rotation(monkeypatch):
    """Enabled (the default since turn 23), the degraded window holds whatever
    rotation the last trusted (`centering='saturn'`) frame had, instead of
    resetting to 0 -- and updates again once trust resumes. Set explicitly
    rather than relying on the default, so this test doesn't silently stop
    covering the "on" behaviour if the default ever changes again."""
    monkeypatch.setattr(config, "SCALE_ROTATION_CARRY_FORWARD", True)

    conn = _conn()
    _add(conn, "GOOD_BEFORE", BEFORE, 40.0)
    _add(conn, "DEGRADED_A", DEGRADED_A, 40.0)
    _add(conn, "DEGRADED_B", DEGRADED_B, 40.0)
    _add(conn, "GOOD_AFTER", AFTER, 41.0)  # a different pole angle -> different target

    SaturnCenteredScaledStage().run(conn)

    before = _rotation(conn, "GOOD_BEFORE")
    after = _rotation(conn, "GOOD_AFTER")
    assert before["rotation_deg"] != after["rotation_deg"], (
        "fixture must have two distinct trusted targets to prove which one was held"
    )

    for pid in ("DEGRADED_A", "DEGRADED_B"):
        r = _rotation(conn, pid)
        assert r["centering"] == "source"
        assert r["rotation_deg"] == before["rotation_deg"], (
            "held rotation must match the *preceding* trusted frame, not the following one"
        )


def test_carry_forward_seeds_from_the_database_when_resuming(monkeypatch):
    """A resumed run must not start blind: the first pending degraded-window
    row needs the last trusted rotation from *already-committed* rows, not
    just rows in this call's own `pending` list.
    """
    monkeypatch.setattr(config, "SCALE_ROTATION_CARRY_FORWARD", True)

    conn = _conn()
    _add(conn, "GOOD_BEFORE", BEFORE, 40.0)

    # First pass: only the trusted frame exists yet -- simulates an
    # interrupted run that got this far and no further.
    SaturnCenteredScaledStage().run(conn)
    before = _rotation(conn, "GOOD_BEFORE")
    assert before is not None and before["centering"] == "saturn"

    # Second pass: DEGRADED_A now appears and is the only pending row.
    # GOOD_BEFORE is already `done`, so it is *not* in this call's own
    # `pending` list -- the seed must come from the database, not from an
    # empty in-memory carry that would otherwise default to 0.0.
    _add(conn, "DEGRADED_A", DEGRADED_A, 40.0)
    SaturnCenteredScaledStage().run(conn)
    after = _rotation(conn, "DEGRADED_A")
    assert after["centering"] == "source"
    assert after["rotation_deg"] == before["rotation_deg"]
