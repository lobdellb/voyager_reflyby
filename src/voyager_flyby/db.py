"""SQLite connection and shared persistence helpers."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from voyager_flyby import config


def _adapt_datetime(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("SQLite timestamps must be timezone-aware")
    return value.astimezone(UTC).isoformat()


def _convert_timestamp(raw: bytes) -> datetime:
    value = datetime.fromisoformat(raw.decode("ascii"))
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("database contains a timezone-naive timestamp")
    return value.astimezone(UTC)


sqlite3.register_adapter(datetime, _adapt_datetime)
sqlite3.register_converter("TIMESTAMP", _convert_timestamp)


def connect(path: str | Path | None = None) -> sqlite3.Connection:
    """Open a configured SQLite connection and ensure shared state exists."""
    db_path = Path(path) if path is not None else config.DB_PATH
    if str(db_path) != ":memory:":
        db_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(
        str(db_path),
        detect_types=sqlite3.PARSE_DECLTYPES,
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    ensure_pipeline_state(connection)
    return connection


def ensure_pipeline_state(connection: sqlite3.Connection) -> None:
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


@contextmanager
def transaction(connection: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Commit a unit of work or roll it back on failure."""
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise


def completed_product_ids(connection: sqlite3.Connection, stage: str) -> set[str]:
    rows = connection.execute(
        "SELECT product_id FROM pipeline_state WHERE stage = ?", (stage,)
    )
    return {row["product_id"] for row in rows}


def mark_complete(
    connection: sqlite3.Connection,
    stage: str,
    product_id: str,
    *,
    completed_at: datetime | None = None,
) -> None:
    connection.execute(
        """
        INSERT INTO pipeline_state(stage, product_id, completed_at)
        VALUES (?, ?, ?)
        ON CONFLICT(stage, product_id) DO UPDATE SET
            completed_at = excluded.completed_at
        """,
        (stage, product_id, completed_at or datetime.now(UTC)),
    )


def delete_state(
    connection: sqlite3.Connection,
    stages: Sequence[str],
    product_id: str | None = None,
) -> int:
    if not stages:
        return 0
    placeholders = ", ".join("?" for _ in stages)
    sql = f"DELETE FROM pipeline_state WHERE stage IN ({placeholders})"
    parameters: list[str] = list(stages)
    if product_id is not None:
        sql += " AND product_id = ?"
        parameters.append(product_id)
    cursor = connection.execute(sql, parameters)
    return cursor.rowcount


def horizons_state_at(
    at: datetime, connection: sqlite3.Connection | None = None
) -> tuple[tuple[float, float, float, float, float, float] | None, str | None]:
    """Linearly interpolate the Saturn-relative state at an aware UTC time."""
    if at.tzinfo is None or at.utcoffset() is None:
        return None, "requested time must be timezone-aware"
    owns_connection = connection is None
    if connection is None:
        connection = connect()
    try:
        before = connection.execute(
            """
            SELECT * FROM horizons_state
            WHERE time <= ? ORDER BY time DESC LIMIT 1
            """,
            (at.astimezone(UTC),),
        ).fetchone()
        after = connection.execute(
            """
            SELECT * FROM horizons_state
            WHERE time >= ? ORDER BY time ASC LIMIT 1
            """,
            (at.astimezone(UTC),),
        ).fetchone()
    except sqlite3.OperationalError as error:
        return None, f"Horizons state is unavailable: {error}"
    finally:
        if owns_connection:
            connection.close()

    if before is None or after is None:
        return None, "requested time is outside Horizons coverage"

    columns = ("x_km", "y_km", "z_km", "vx_km_s", "vy_km_s", "vz_km_s")
    if before["time"] == after["time"]:
        return tuple(float(before[column]) for column in columns), None

    interval = (after["time"] - before["time"]).total_seconds()
    fraction = (at.astimezone(UTC) - before["time"]).total_seconds() / interval
    state = tuple(
        float(before[column])
        + fraction * (float(after[column]) - float(before[column]))
        for column in columns
    )
    return state, None
