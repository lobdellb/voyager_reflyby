from datetime import UTC, datetime, timedelta

import pytest

from voyager_flyby.db import connect, horizons_state_at


def test_datetime_round_trip_is_utc_aware() -> None:
    connection = connect(":memory:")
    connection.execute("CREATE TABLE sample(time TIMESTAMP)")
    original = datetime(1980, 11, 12, 12, 30, tzinfo=UTC)
    connection.execute("INSERT INTO sample VALUES (?)", (original,))

    restored = connection.execute("SELECT time FROM sample").fetchone()["time"]

    assert restored == original
    assert restored.tzinfo is UTC


def test_naive_database_datetime_is_rejected() -> None:
    connection = connect(":memory:")
    connection.execute("CREATE TABLE sample(time TIMESTAMP)")

    with pytest.raises(ValueError, match="timezone-aware"):
        connection.execute("INSERT INTO sample VALUES (?)", (datetime(1980, 1, 1),))


def test_horizons_state_interpolates_and_handles_boundaries() -> None:
    connection = connect(":memory:")
    connection.execute(
        """
        CREATE TABLE horizons_state (
            time TIMESTAMP PRIMARY KEY,
            x_km REAL,
            y_km REAL,
            z_km REAL,
            vx_km_s REAL,
            vy_km_s REAL,
            vz_km_s REAL
        )
        """
    )
    start = datetime(1980, 11, 12, tzinfo=UTC)
    rows = [
        (start, 0, 1, 2, 3, 4, 5),
        (start + timedelta(minutes=10), 10, 11, 12, 13, 14, 15),
    ]
    connection.executemany(
        "INSERT INTO horizons_state VALUES (?, ?, ?, ?, ?, ?, ?)",
        rows,
    )

    exact, reason = horizons_state_at(start, connection=connection)
    middle, middle_reason = horizons_state_at(
        start + timedelta(minutes=5),
        connection=connection,
    )
    outside, outside_reason = horizons_state_at(
        start - timedelta(seconds=1),
        connection=connection,
    )

    assert tuple(exact or ()) == (0, 1, 2, 3, 4, 5)
    assert reason is None
    assert tuple(middle or ()) == (5, 6, 7, 8, 9, 10)
    assert middle_reason is None
    assert outside is None
    assert "outside Horizons coverage" in (outside_reason or "")


def test_horizons_state_reports_missing_table() -> None:
    state, reason = horizons_state_at(
        datetime(1980, 1, 1, tzinfo=UTC),
        connection=connect(":memory:"),
    )

    assert state is None
    assert "unavailable" in (reason or "")
