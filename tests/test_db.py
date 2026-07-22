from datetime import UTC, datetime, timedelta, timezone

import pytest

from voyager_flyby import db


def test_timestamp_roundtrip_is_utc_aware(conn):
    conn.execute("CREATE TABLE t (ts TIMESTAMP)")
    original = datetime(1980, 11, 12, 5, 41, 13, 500000, tzinfo=UTC)
    conn.execute("INSERT INTO t VALUES (?)", (original,))
    row = conn.execute("SELECT ts FROM t").fetchone()
    assert row["ts"] == original
    assert row["ts"].tzinfo is not None


def test_timestamp_roundtrip_normalizes_to_utc(conn):
    conn.execute("CREATE TABLE t (ts TIMESTAMP)")
    est = timezone(timedelta(hours=-5))
    conn.execute("INSERT INTO t VALUES (?)", (datetime(1980, 1, 1, 0, 0, tzinfo=est),))
    row = conn.execute("SELECT ts FROM t").fetchone()
    assert row["ts"] == datetime(1980, 1, 1, 5, 0, tzinfo=UTC)
    assert row["ts"].utcoffset() == timedelta(0)


def test_naive_datetime_is_rejected(conn):
    conn.execute("CREATE TABLE t (ts TIMESTAMP)")
    with pytest.raises(Exception, match="naive"):
        conn.execute("INSERT INTO t VALUES (?)", (datetime(1980, 1, 1),))


def test_pipeline_state_helpers(conn):
    assert db.done_ids(conn, "somestage") == set()
    db.mark_done(conn, "somestage", "P1")
    db.mark_done(conn, "somestage", "P2")
    db.mark_done(conn, "otherstage", "P1")
    conn.commit()
    assert db.done_ids(conn, "somestage") == {"P1", "P2"}

    assert db.clear_state(conn, "somestage", "P1") == 1
    assert db.done_ids(conn, "somestage") == {"P2"}
    assert db.clear_state(conn, "somestage") == 1
    assert db.done_ids(conn, "somestage") == set()
    assert db.done_ids(conn, "otherstage") == {"P1"}


def test_mark_done_stage_scoped_uses_empty_product(conn):
    db.mark_done(conn, "horizons")
    conn.commit()
    assert db.done_ids(conn, "horizons") == {""}


def _horizons_rows(conn, rows):
    conn.execute(
        "CREATE TABLE horizons_state (time TIMESTAMP PRIMARY KEY, x_km REAL, y_km REAL,"
        " z_km REAL, vx_km_s REAL, vy_km_s REAL, vz_km_s REAL)"
    )
    conn.executemany("INSERT INTO horizons_state VALUES (?, ?, ?, ?, ?, ?, ?)", rows)


def test_horizons_state_at_interpolates(conn):
    t0 = datetime(1980, 11, 11, 0, 0, tzinfo=UTC)
    t1 = t0 + timedelta(minutes=10)
    _horizons_rows(
        conn,
        [(t0, 100.0, 200.0, 300.0, 1.0, 2.0, 3.0), (t1, 200.0, 400.0, 600.0, 3.0, 4.0, 5.0)],
    )
    state, reason = db.horizons_state_at(conn, t0 + timedelta(minutes=5))
    assert reason is None
    assert state == pytest.approx((150.0, 300.0, 450.0, 2.0, 3.0, 4.0))

    exact, reason = db.horizons_state_at(conn, t0)
    assert reason is None
    assert exact == pytest.approx((100.0, 200.0, 300.0, 1.0, 2.0, 3.0))


def test_horizons_state_at_out_of_range(conn):
    t0 = datetime(1980, 11, 11, 0, 0, tzinfo=UTC)
    _horizons_rows(conn, [(t0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0)])
    state, reason = db.horizons_state_at(conn, t0 - timedelta(hours=1))
    assert state is None and "before" in reason
    state, reason = db.horizons_state_at(conn, t0 + timedelta(hours=1))
    assert state is None and "after" in reason


def test_horizons_state_at_empty_table(conn):
    _horizons_rows(conn, [])
    state, reason = db.horizons_state_at(conn, datetime(1980, 1, 1, tzinfo=UTC))
    assert state is None and "empty" in reason
