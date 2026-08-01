"""Tests for db helpers and Horizons interpolation."""

from datetime import UTC, datetime, timedelta

from voyager_flyby import db


def test_schema_and_pipeline_state(mem_db):
    db.mark_completed(mem_db, "ingest", "P1")
    mem_db.commit()
    assert db.is_completed(mem_db, "ingest", "P1")
    assert not db.is_completed(mem_db, "ingest", "P2")
    assert db.completed_product_ids(mem_db, "ingest") == {"P1"}
    n = db.clear_stage(mem_db, "ingest", "P1")
    assert n == 1
    assert not db.is_completed(mem_db, "ingest", "P1")


def test_horizons_interpolation(mem_db):
    t0 = datetime(1980, 11, 12, 0, 0, tzinfo=UTC)
    t1 = t0 + timedelta(minutes=10)
    mem_db.execute(
        """
        INSERT INTO horizons_state VALUES (?, 0, 0, 0, 0, 0, 0)
        """,
        (t0,),
    )
    mem_db.execute(
        """
        INSERT INTO horizons_state VALUES (?, 10, 20, 30, 1, 2, 3)
        """,
        (t1,),
    )
    mem_db.commit()

    mid = t0 + timedelta(minutes=5)
    state, reason = db.horizons_state_at(mem_db, mid)
    assert reason is None
    assert state is not None
    assert abs(state[0] - 5.0) < 1e-9
    assert abs(state[1] - 10.0) < 1e-9

    exact, reason = db.horizons_state_at(mem_db, t0)
    assert reason is None
    assert exact == (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)

    before, reason = db.horizons_state_at(mem_db, t0 - timedelta(hours=1))
    assert before is None
    assert reason is not None

    after, reason = db.horizons_state_at(mem_db, t1 + timedelta(hours=1))
    assert after is None
    assert reason is not None


def test_horizons_empty(mem_db):
    state, reason = db.horizons_state_at(mem_db, datetime(1980, 1, 1, tzinfo=UTC))
    assert state is None
    assert "empty" in reason
