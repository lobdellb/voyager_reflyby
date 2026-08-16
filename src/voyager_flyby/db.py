"""SQLite connection, state, and interpolation helpers."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple

from voyager_flyby import config


class HorizonsState(NamedTuple):
    """A Saturn-relative Cartesian state vector."""

    x_km: float
    y_km: float
    z_km: float
    vx_km_s: float
    vy_km_s: float
    vz_km_s: float


def _adapt_datetime(value: datetime) -> str:
    if value.tzinfo is None:
        raise ValueError("cannot store a naive datetime")
    return value.astimezone(UTC).isoformat()


def _convert_datetime(raw: bytes) -> datetime:
    value = datetime.fromisoformat(raw.decode())
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


sqlite3.register_adapter(datetime, _adapt_datetime)
sqlite3.register_converter("TIMESTAMP", _convert_datetime)


def connect(path: str | Path | None = None) -> sqlite3.Connection:
    """Open the pipeline database with consistent typing and row access."""

    resolved = str(path if path is not None else config.DB_PATH)
    if resolved != ":memory:":
        Path(resolved).parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(
        resolved,
        detect_types=sqlite3.PARSE_DECLTYPES,
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    setup_pipeline_state(connection)
    return connection


def setup_pipeline_state(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS pipeline_state (
            stage        TEXT NOT NULL,
            product_id   TEXT NOT NULL,
            completed_at TIMESTAMP NOT NULL,
            PRIMARY KEY (stage, product_id)
        )
        """
    )
    connection.commit()


def completed_ids(connection: sqlite3.Connection, stage: str) -> set[str]:
    rows = connection.execute(
        "SELECT product_id FROM pipeline_state WHERE stage = ?",
        (stage,),
    )
    return {row["product_id"] for row in rows}


def is_complete(
    connection: sqlite3.Connection,
    stage: str,
    product_id: str,
) -> bool:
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
    product_id: str,
    *,
    completed_at: datetime | None = None,
) -> None:
    connection.execute(
        """
        INSERT INTO pipeline_state(stage, product_id, completed_at)
        VALUES (?, ?, ?)
        ON CONFLICT(stage, product_id)
        DO UPDATE SET completed_at = excluded.completed_at
        """,
        (stage, product_id, completed_at or datetime.now(UTC)),
    )


def delete_completion(
    connection: sqlite3.Connection,
    stage: str,
    product_id: str | None = None,
) -> int:
    if product_id is None:
        cursor = connection.execute(
            "DELETE FROM pipeline_state WHERE stage = ?",
            (stage,),
        )
    else:
        cursor = connection.execute(
            "DELETE FROM pipeline_state WHERE stage = ? AND product_id = ?",
            (stage, product_id),
        )
    return cursor.rowcount


def horizons_state_at(
    time: datetime,
    connection: sqlite3.Connection | None = None,
) -> tuple[HorizonsState | None, str | None]:
    """Return a linearly interpolated Horizons state at ``time``."""

    if time.tzinfo is None:
        return None, "requested time must be timezone-aware"
    owns_connection = connection is None
    connection = connection or connect()
    try:
        before = connection.execute(
            """
            SELECT *
            FROM horizons_state
            WHERE time <= ?
            ORDER BY time DESC
            LIMIT 1
            """,
            (time.astimezone(UTC),),
        ).fetchone()
        after = connection.execute(
            """
            SELECT *
            FROM horizons_state
            WHERE time >= ?
            ORDER BY time ASC
            LIMIT 1
            """,
            (time.astimezone(UTC),),
        ).fetchone()
    except sqlite3.OperationalError:
        return None, "Horizons state is unavailable"
    finally:
        if owns_connection:
            connection.close()

    if before is None:
        return None, "requested time is before the fetched Horizons range"
    if after is None:
        return None, "requested time is after the fetched Horizons range"

    columns = ("x_km", "y_km", "z_km", "vx_km_s", "vy_km_s", "vz_km_s")
    if before["time"] == after["time"]:
        return HorizonsState(*(float(before[column]) for column in columns)), None

    span = (after["time"] - before["time"]).total_seconds()
    fraction = (time.astimezone(UTC) - before["time"]).total_seconds() / span
    values = [
        float(before[column])
        + fraction * (float(after[column]) - float(before[column]))
        for column in columns
    ]
    return HorizonsState(*values), None
