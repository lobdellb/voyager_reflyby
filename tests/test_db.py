from datetime import UTC, datetime, timedelta, timezone

import pytest

from voyager_flyby import db


def test_connect_creates_parent_and_schema_idempotently(tmp_path) -> None:
    path = tmp_path / "nested" / "state.sqlite"
    connection = db.connect(path)
    db.ensure_pipeline_state(connection)
    db.ensure_pipeline_state(connection)

    assert path.is_file()
    sql = connection.execute(
        "SELECT sql FROM sqlite_master WHERE name = 'pipeline_state'"
    ).fetchone()["sql"]
    assert "PRIMARY KEY (stage, product_id)" in sql
    assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    connection.close()


def test_connect_reads_configured_path_at_call_time(tmp_path, monkeypatch) -> None:
    configured = tmp_path / "configured" / "cache.sqlite"
    monkeypatch.setattr(db.config, "DB_PATH", configured)
    connection = db.connect()
    connection.close()
    assert configured.is_file()


def test_utc_timestamp_round_trip_and_normalization(tmp_path) -> None:
    connection = db.connect(tmp_path / "state.sqlite")
    instant = datetime(1980, 11, 12, 23, 46, 30, 123456, tzinfo=UTC)
    equivalent = instant.astimezone(timezone(timedelta(hours=-6)))
    with connection:
        db.record_completion(connection, "ingest", "A", completed_at=equivalent)

    stored = connection.execute(
        "SELECT completed_at FROM pipeline_state WHERE product_id = 'A'"
    ).fetchone()[0]
    assert stored == instant
    assert stored.tzinfo is UTC


def test_naive_timestamps_are_rejected(tmp_path) -> None:
    connection = db.connect(tmp_path / "state.sqlite")
    with pytest.raises(ValueError, match="timezone-aware"):
        db.record_completion(
            connection,
            "ingest",
            "A",
            completed_at=datetime(1980, 1, 1),
        )


def test_completion_helpers_and_transaction_rollback(tmp_path) -> None:
    connection = db.connect(tmp_path / "state.sqlite")
    with pytest.raises(RuntimeError, match="abort"), connection:
        db.record_completion(connection, "ingest", "A")
        raise RuntimeError("abort")

    assert not db.is_complete(connection, "ingest", "A")
    with connection:
        db.record_completion(connection, "ingest", "B")
        db.record_completion(connection, "ingest", "A")
        db.record_completion(connection, "qc", "A")
    assert db.completed_product_ids(connection, "ingest") == {"A", "B"}
    assert db.delete_completion(connection, "ingest", "A") == ("A",)
    assert db.delete_completion(connection, "ingest") == ("B",)
    assert db.completed_product_ids(connection, "ingest") == set()
    assert db.is_complete(connection, "qc", "A")


def _create_horizons_table(connection) -> None:
    connection.execute(
        """
        CREATE TABLE horizons_state (
            time TIMESTAMP PRIMARY KEY,
            x_km REAL NOT NULL,
            y_km REAL NOT NULL,
            z_km REAL NOT NULL,
            vx_km_s REAL NOT NULL,
            vy_km_s REAL NOT NULL,
            vz_km_s REAL NOT NULL
        )
        """
    )


def test_horizons_exact_hit_and_interpolation(tmp_path) -> None:
    connection = db.connect(tmp_path / "state.sqlite")
    _create_horizons_table(connection)
    start = datetime(1980, 11, 12, 0, 0, tzinfo=UTC)
    end = start + timedelta(minutes=10)
    with connection:
        connection.executemany(
            "INSERT INTO horizons_state VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (start, 0.0, 10.0, -10.0, 1.0, 2.0, 3.0),
                (end, 10.0, 30.0, 0.0, 3.0, 6.0, 9.0),
            ],
        )

    assert db.horizons_state_at(start, connection=connection) == (
        (0.0, 10.0, -10.0, 1.0, 2.0, 3.0),
        None,
    )
    assert db.horizons_state_at(
        start + timedelta(minutes=2, seconds=30), connection=connection
    ) == ((2.5, 15.0, -7.5, 1.5, 3.0, 4.5), None)


def test_horizons_empty_missing_and_out_of_range(tmp_path) -> None:
    connection = db.connect(tmp_path / "state.sqlite")
    instant = datetime(1980, 11, 12, tzinfo=UTC)
    state, reason = db.horizons_state_at(instant, connection=connection)
    assert state is None
    assert "missing" in reason

    _create_horizons_table(connection)
    state, reason = db.horizons_state_at(instant, connection=connection)
    assert state is None
    assert "empty" in reason

    with connection:
        connection.execute(
            "INSERT INTO horizons_state VALUES (?, 0, 0, 0, 0, 0, 0)",
            (instant,),
        )
    before = db.horizons_state_at(instant - timedelta(seconds=1), connection=connection)
    after = db.horizons_state_at(instant + timedelta(seconds=1), connection=connection)
    assert before[0] is None and "before" in before[1]
    assert after[0] is None and "after" in after[1]


def test_horizons_rejects_naive_query_time(tmp_path) -> None:
    connection = db.connect(tmp_path / "state.sqlite")
    with pytest.raises(ValueError, match="timezone-aware"):
        db.horizons_state_at(datetime(1980, 1, 1), connection=connection)
