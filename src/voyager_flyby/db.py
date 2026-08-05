"""SQLite connection, pipeline-state, and Horizons interpolation helpers."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from voyager_flyby import config

type HorizonsState = tuple[float, float, float, float, float, float]


def _as_utc(value: datetime) -> datetime:
    """Return an aware datetime normalized to UTC."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("SQLite timestamps must be timezone-aware")
    return value.astimezone(UTC)


def _adapt_datetime(value: datetime) -> str:
    return _as_utc(value).isoformat(sep=" ", timespec="microseconds")


def _convert_timestamp(raw: bytes) -> datetime:
    value = datetime.fromisoformat(raw.decode("utf-8"))
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("database TIMESTAMP value is missing a UTC offset")
    return value.astimezone(UTC)


sqlite3.register_adapter(datetime, _adapt_datetime)
sqlite3.register_converter("TIMESTAMP", _convert_timestamp)


def connect(db_path: str | Path | None = None) -> sqlite3.Connection:
    """Open the configured database and ensure the shared state schema exists.

    Stage-specific tables intentionally remain the responsibility of their stages.
    The returned connection uses :class:`sqlite3.Row` and explicit foreign-key
    enforcement. Callers use ``with connection:`` for data-write transactions.
    """
    configured_path = config.DB_PATH if db_path is None else db_path
    path = (
        Path(configured_path)
        if not isinstance(configured_path, Path)
        else configured_path
    )
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(
        str(path),
        detect_types=sqlite3.PARSE_DECLTYPES,
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    ensure_pipeline_state(connection)
    return connection


def ensure_pipeline_state(connection: sqlite3.Connection) -> None:
    """Create the shared completion table, idempotently."""
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS pipeline_state (
            stage TEXT NOT NULL,
            product_id TEXT NOT NULL,
            completed_at TIMESTAMP NOT NULL,
            PRIMARY KEY (stage, product_id)
        )
        """
    )
    connection.commit()


def completed_product_ids(connection: sqlite3.Connection, stage: str) -> set[str]:
    """Return every completion key recorded for ``stage``."""
    rows = connection.execute(
        "SELECT product_id FROM pipeline_state WHERE stage = ?", (stage,)
    )
    return {str(row["product_id"]) for row in rows}


def is_complete(
    connection: sqlite3.Connection, stage: str, product_id: str = ""
) -> bool:
    """Return whether a completion marker is present."""
    row = connection.execute(
        """
        SELECT 1
        FROM pipeline_state
        WHERE stage = ? AND product_id = ?
        """,
        (stage, product_id),
    ).fetchone()
    return row is not None


def record_completion(
    connection: sqlite3.Connection,
    stage: str,
    product_id: str = "",
    *,
    completed_at: datetime | None = None,
) -> None:
    """Upsert a completion marker without committing the caller's transaction."""
    timestamp = _as_utc(completed_at or datetime.now(UTC))
    connection.execute(
        """
        INSERT INTO pipeline_state (stage, product_id, completed_at)
        VALUES (?, ?, ?)
        ON CONFLICT(stage, product_id) DO UPDATE SET
            completed_at = excluded.completed_at
        """,
        (stage, product_id, timestamp),
    )


def delete_completion(
    connection: sqlite3.Connection,
    stage: str,
    product_id: str | None = None,
) -> tuple[str, ...]:
    """Delete completion markers and return the removed product keys.

    The helper does not commit, allowing a multi-stage cascade to be atomic.
    ``product_id=None`` means every marker for the stage; ``""`` addresses a
    stage-scoped singleton marker.
    """
    if product_id is None:
        rows = connection.execute(
            """
            SELECT product_id
            FROM pipeline_state
            WHERE stage = ?
            ORDER BY product_id
            """,
            (stage,),
        ).fetchall()
        connection.execute("DELETE FROM pipeline_state WHERE stage = ?", (stage,))
    else:
        rows = connection.execute(
            """
            SELECT product_id
            FROM pipeline_state
            WHERE stage = ? AND product_id = ?
            """,
            (stage, product_id),
        ).fetchall()
        connection.execute(
            "DELETE FROM pipeline_state WHERE stage = ? AND product_id = ?",
            (stage, product_id),
        )
    return tuple(str(row["product_id"]) for row in rows)


def horizons_state_at(
    time: datetime,
    *,
    connection: sqlite3.Connection | None = None,
    db_path: str | Path | None = None,
) -> tuple[HorizonsState | None, str | None]:
    """Return an exact or linearly interpolated Voyager state at ``time``.

    The returned state is ``(x, y, z, vx, vy, vz)``. Empty or missing coverage
    and either out-of-range side return ``(None, reason)`` rather than raising.
    Naive query datetimes are rejected because silently guessing a timezone would
    make interpolation scientifically ambiguous.
    """
    query_time = _as_utc(time)
    owns_connection = connection is None
    if connection is None:
        connection = connect(db_path)

    try:
        try:
            rows = connection.execute(
                """
                SELECT time, x_km, y_km, z_km, vx_km_s, vy_km_s, vz_km_s
                FROM horizons_state
                ORDER BY time
                """
            ).fetchall()
        except sqlite3.OperationalError as exc:
            if "no such table" not in str(exc).lower():
                raise
            return None, "Horizons coverage is unavailable: horizons_state is missing"

        if not rows:
            return None, "Horizons coverage is empty"

        first_time = _as_utc(rows[0]["time"])
        last_time = _as_utc(rows[-1]["time"])
        if query_time < first_time:
            return (
                None,
                f"requested time {query_time.isoformat()} is before Horizons "
                f"coverage starting {first_time.isoformat()}",
            )
        if query_time > last_time:
            return (
                None,
                f"requested time {query_time.isoformat()} is after Horizons "
                f"coverage ending {last_time.isoformat()}",
            )

        columns = ("x_km", "y_km", "z_km", "vx_km_s", "vy_km_s", "vz_km_s")
        for index, row in enumerate(rows):
            row_time = _as_utc(row["time"])
            if row_time == query_time:
                return tuple(float(row[column]) for column in columns), None  # type: ignore[return-value]
            if row_time > query_time:
                previous = rows[index - 1]
                previous_time = _as_utc(previous["time"])
                fraction = (query_time - previous_time) / (row_time - previous_time)
                state = tuple(
                    float(previous[column])
                    + fraction * (float(row[column]) - float(previous[column]))
                    for column in columns
                )
                return state, None  # type: ignore[return-value]

        raise AssertionError("covered Horizons timestamp was not bracketed")
    finally:
        if owns_connection:
            connection.close()
