import sqlite3
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from voyager_flyby.db import (
    count_completion,
    delete_completion_rows,
    horizons_state_at,
    list_completed_product_ids,
    mark_complete,
    mark_stage_complete,
    transaction,
)


def test_connect_creates_parent_directory_and_configures_rows(
    db_path: Path, db_connection: sqlite3.Connection
) -> None:
    assert db_path.parent.is_dir()
    assert db_path.is_file()
    assert db_connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1

    row = db_connection.execute("SELECT 7 AS answer").fetchone()
    assert row["answer"] == 7


def test_pipeline_state_has_exact_schema(db_connection: sqlite3.Connection) -> None:
    columns = db_connection.execute("PRAGMA table_info(pipeline_state)").fetchall()
    assert [
        (column["name"], column["type"], column["notnull"], column["pk"])
        for column in columns
    ] == [
        ("stage", "TEXT", 1, 1),
        ("product_id", "TEXT", 1, 2),
        ("completed_at", "TIMESTAMP", 1, 0),
    ]


def test_aware_timestamp_round_trip_normalizes_to_utc(
    db_connection: sqlite3.Connection,
) -> None:
    db_connection.execute("CREATE TABLE moments (at TIMESTAMP NOT NULL)")
    source = datetime(
        1980,
        11,
        12,
        1,
        15,
        30,
        123456,
        tzinfo=timezone(timedelta(hours=3)),
    )

    db_connection.execute("INSERT INTO moments VALUES (?)", (source,))
    result = db_connection.execute("SELECT at FROM moments").fetchone()["at"]

    assert result == source.astimezone(UTC)
    assert result.tzinfo is UTC


def test_naive_timestamps_are_rejected(db_connection: sqlite3.Connection) -> None:
    db_connection.execute("CREATE TABLE moments (at TIMESTAMP NOT NULL)")

    with pytest.raises(ValueError, match="timezone-aware"):
        db_connection.execute("INSERT INTO moments VALUES (?)", (datetime(1980, 1, 1),))


def test_transaction_commits_and_rolls_back(db_connection: sqlite3.Connection) -> None:
    db_connection.execute("CREATE TABLE values_table (value INTEGER)")

    with transaction(db_connection):
        db_connection.execute("INSERT INTO values_table VALUES (1)")
    assert [
        row["value"]
        for row in db_connection.execute("SELECT value FROM values_table").fetchall()
    ] == [1]

    with pytest.raises(RuntimeError, match="abort"):
        with transaction(db_connection):
            db_connection.execute("INSERT INTO values_table VALUES (2)")
            raise RuntimeError("abort transaction")

    assert [
        row["value"]
        for row in db_connection.execute("SELECT value FROM values_table").fetchall()
    ] == [1]


def test_nested_transaction_is_rejected(db_connection: sqlite3.Connection) -> None:
    with transaction(db_connection):
        with pytest.raises(RuntimeError, match="cannot be nested"):
            with transaction(db_connection):
                pass


def test_pipeline_state_crud_and_count(db_connection: sqlite3.Connection) -> None:
    first = datetime(1980, 11, 10, tzinfo=UTC)
    second = datetime(1980, 11, 11, tzinfo=UTC)
    with transaction(db_connection):
        mark_complete(db_connection, "ingest", "B", completed_at=first)
        mark_complete(db_connection, "ingest", "A", completed_at=first)
        mark_complete(db_connection, "qc", "A", completed_at=first)
        mark_stage_complete(db_connection, "horizons", completed_at=first)

    assert list_completed_product_ids(db_connection, "ingest") == ["A", "B"]
    assert list_completed_product_ids(db_connection, "horizons") == [""]
    assert count_completion(db_connection, "ingest", {"A", "B", "C"}) == (2, 1)
    assert count_completion(db_connection, "ingest", ["A", "A"]) == (1, 0)

    with transaction(db_connection):
        mark_complete(db_connection, "ingest", "A", completed_at=second)
    refreshed = db_connection.execute(
        """
        SELECT completed_at
        FROM pipeline_state
        WHERE stage = 'ingest' AND product_id = 'A'
        """
    ).fetchone()["completed_at"]
    assert refreshed == second

    with transaction(db_connection):
        assert delete_completion_rows(db_connection, "ingest", "A") == 1
    assert list_completed_product_ids(db_connection, "ingest") == ["B"]

    with transaction(db_connection):
        assert delete_completion_rows(db_connection, "ingest") == 1
        assert delete_completion_rows(db_connection, "missing") == 0
    assert list_completed_product_ids(db_connection, "ingest") == []
    assert list_completed_product_ids(db_connection, "qc") == ["A"]


def test_state_helpers_participate_in_callers_transaction(
    db_connection: sqlite3.Connection,
) -> None:
    with pytest.raises(RuntimeError, match="stage failed"):
        with transaction(db_connection):
            mark_complete(db_connection, "ingest", "A")
            raise RuntimeError("stage failed")

    assert list_completed_product_ids(db_connection, "ingest") == []


def test_horizons_exact_and_interpolated_lookup(
    db_connection: sqlite3.Connection,
) -> None:
    create_horizons_table(db_connection)
    start = datetime(1980, 11, 12, tzinfo=UTC)
    end = start + timedelta(minutes=10)
    insert_state(db_connection, start, (0, 10, -10, 1, 2, 3))
    insert_state(db_connection, end, (10, 30, 0, 3, 6, 9))

    assert horizons_state_at(db_connection, start) == (
        (0.0, 10.0, -10.0, 1.0, 2.0, 3.0),
        None,
    )
    interpolated = horizons_state_at(
        db_connection, start + timedelta(minutes=2, seconds=30)
    )
    assert interpolated == (
        (2.5, 15.0, -7.5, 1.5, 3.0, 4.5),
        None,
    )


def test_horizons_empty_table_has_reason(db_connection: sqlite3.Connection) -> None:
    create_horizons_table(db_connection)

    state, reason = horizons_state_at(db_connection, datetime(1980, 1, 1, tzinfo=UTC))

    assert state is None
    assert reason == "no Horizons state samples are available"


@pytest.mark.parametrize(
    ("offset_minutes", "reason_fragment"),
    [
        (-1, "before Horizons coverage starting at"),
        (11, "after Horizons coverage ending at"),
    ],
)
def test_horizons_single_sided_lookup_has_coverage_reason(
    db_connection: sqlite3.Connection,
    offset_minutes: int,
    reason_fragment: str,
) -> None:
    create_horizons_table(db_connection)
    start = datetime(1980, 11, 12, tzinfo=UTC)
    end = start + timedelta(minutes=10)
    insert_state(db_connection, start, (0, 0, 0, 0, 0, 0))
    insert_state(db_connection, end, (1, 1, 1, 1, 1, 1))
    requested = start + timedelta(minutes=offset_minutes)

    state, reason = horizons_state_at(db_connection, requested)

    assert state is None
    assert reason is not None
    assert requested.isoformat() in reason
    assert reason_fragment in reason


def test_horizons_one_sample_exact_and_out_of_range(
    db_connection: sqlite3.Connection,
) -> None:
    create_horizons_table(db_connection)
    sample_time = datetime(1980, 11, 12, tzinfo=UTC)
    insert_state(db_connection, sample_time, (1, 2, 3, 4, 5, 6))

    assert horizons_state_at(db_connection, sample_time) == (
        (1.0, 2.0, 3.0, 4.0, 5.0, 6.0),
        None,
    )
    state, reason = horizons_state_at(
        db_connection, sample_time + timedelta(microseconds=1)
    )
    assert state is None
    assert reason is not None and "after Horizons coverage" in reason


def test_horizons_rejects_naive_requested_time(
    db_connection: sqlite3.Connection,
) -> None:
    create_horizons_table(db_connection)
    with pytest.raises(ValueError, match="timezone-aware"):
        horizons_state_at(db_connection, datetime(1980, 1, 1))


def create_horizons_table(connection: sqlite3.Connection) -> None:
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


def insert_state(
    connection: sqlite3.Connection,
    at: datetime,
    state: tuple[float, float, float, float, float, float],
) -> None:
    connection.execute(
        "INSERT INTO horizons_state VALUES (?, ?, ?, ?, ?, ?, ?)",
        (at, *state),
    )
