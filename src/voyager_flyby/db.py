"""SQLite connection and shared state helpers."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple

from voyager_flyby import config

PIPELINE_STATE_SCHEMA = """
CREATE TABLE IF NOT EXISTS pipeline_state (
    stage TEXT NOT NULL,
    product_id TEXT NOT NULL,
    completed_at TIMESTAMP NOT NULL,
    PRIMARY KEY (stage, product_id)
)
"""


class HorizonsState(NamedTuple):
    """A Saturn-centered Voyager state vector."""

    x_km: float
    y_km: float
    z_km: float
    vx_km_s: float
    vy_km_s: float
    vz_km_s: float


def _adapt_datetime(value: datetime) -> str:
    if value.tzinfo is None:
        raise ValueError("SQLite timestamps must be timezone-aware")
    return value.astimezone(UTC).isoformat(sep=" ")


def _convert_timestamp(raw: bytes) -> datetime:
    value = datetime.fromisoformat(raw.decode("utf-8"))
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


sqlite3.register_adapter(datetime, _adapt_datetime)
sqlite3.register_converter("TIMESTAMP", _convert_timestamp)


def connect(path: str | Path | None = None) -> sqlite3.Connection:
    """Open the pipeline database and ensure shared schema exists."""
    database_path = Path(path if path is not None else config.DB_PATH)
    database_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(
        database_path,
        detect_types=sqlite3.PARSE_DECLTYPES,
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute(PIPELINE_STATE_SCHEMA)
    connection.commit()
    return connection


def connect_readonly(path: str | Path | None = None) -> sqlite3.Connection:
    """Open an existing pipeline database without allowing writes."""
    database_path = Path(path if path is not None else config.DB_PATH).resolve()
    connection = sqlite3.connect(
        f"file:{database_path}?mode=ro",
        uri=True,
        detect_types=sqlite3.PARSE_DECLTYPES,
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only = ON")
    return connection


def completed_product_ids(connection: sqlite3.Connection, stage: str) -> set[str]:
    """Return completion keys for a stage."""
    rows = connection.execute(
        "SELECT product_id FROM pipeline_state WHERE stage = ?", (stage,)
    )
    return {row["product_id"] for row in rows}


def mark_completed(
    connection: sqlite3.Connection,
    stage: str,
    product_id: str,
    *,
    completed_at: datetime | None = None,
) -> None:
    """Record completion within the caller's transaction."""
    connection.execute(
        """
        INSERT INTO pipeline_state(stage, product_id, completed_at)
        VALUES (?, ?, ?)
        ON CONFLICT(stage, product_id)
        DO UPDATE SET completed_at = excluded.completed_at
        """,
        (stage, product_id, completed_at or datetime.now(UTC)),
    )


def clear_completion(
    connection: sqlite3.Connection,
    stage: str,
    product_id: str | None = None,
) -> int:
    """Delete completion markers and return the affected row count."""
    if product_id is None:
        cursor = connection.execute(
            "DELETE FROM pipeline_state WHERE stage = ?", (stage,)
        )
    else:
        cursor = connection.execute(
            "DELETE FROM pipeline_state WHERE stage = ? AND product_id = ?",
            (stage, product_id),
        )
    return cursor.rowcount


def table_exists(connection: sqlite3.Connection, table: str) -> bool:
    row = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table,),
    ).fetchone()
    return row is not None


def horizons_state_at(
    time: datetime,
    *,
    connection: sqlite3.Connection | None = None,
    db_path: str | Path | None = None,
) -> tuple[HorizonsState | None, str | None]:
    """Interpolate the state vector surrounding *time*."""
    if time.tzinfo is None:
        return None, "requested time must be timezone-aware"
    owns_connection = connection is None
    connection = connection or connect(db_path)
    try:
        if not table_exists(connection, "horizons_state"):
            return None, "Horizons state has not been loaded"
        requested = time.astimezone(UTC)
        before = connection.execute(
            """
            SELECT * FROM horizons_state
            WHERE time <= ?
            ORDER BY time DESC
            LIMIT 1
            """,
            (requested,),
        ).fetchone()
        after = connection.execute(
            """
            SELECT * FROM horizons_state
            WHERE time >= ?
            ORDER BY time ASC
            LIMIT 1
            """,
            (requested,),
        ).fetchone()
        if before is None or after is None:
            first = connection.execute(
                "SELECT time FROM horizons_state ORDER BY time ASC LIMIT 1"
            ).fetchone()
            last = connection.execute(
                "SELECT time FROM horizons_state ORDER BY time DESC LIMIT 1"
            ).fetchone()
            if first is None or last is None:
                return None, "Horizons state table is empty"
            return (
                None,
                f"{requested.isoformat()} is outside Horizons coverage "
                f"[{first['time'].isoformat()}, {last['time'].isoformat()}]",
            )
        fields = ("x_km", "y_km", "z_km", "vx_km_s", "vy_km_s", "vz_km_s")
        if before["time"] == after["time"]:
            return HorizonsState(*(float(before[field]) for field in fields)), None
        duration = (after["time"] - before["time"]).total_seconds()
        fraction = (requested - before["time"]).total_seconds() / duration
        state = HorizonsState(
            *(
                float(before[field])
                + fraction * (float(after[field]) - float(before[field]))
                for field in fields
            )
        )
        return state, None
    finally:
        if owns_connection:
            connection.close()
