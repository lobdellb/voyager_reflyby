"""SQLite access and shared database helpers."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple

from voyager_flyby import config


class HorizonsVector(NamedTuple):
    """A Saturn-relative Voyager state vector."""

    x_km: float
    y_km: float
    z_km: float
    vx_km_s: float
    vy_km_s: float
    vz_km_s: float


def _adapt_datetime(value: datetime) -> str:
    if value.tzinfo is None:
        raise ValueError("database timestamps must be timezone-aware")
    return value.astimezone(UTC).isoformat()


def _convert_datetime(raw: bytes) -> datetime:
    value = datetime.fromisoformat(raw.decode())
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


sqlite3.register_adapter(datetime, _adapt_datetime)
sqlite3.register_converter("TIMESTAMP", _convert_datetime)


def connect(path: Path | str = config.DB_PATH) -> sqlite3.Connection:
    """Open a configured SQLite connection and create shared state."""

    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(
        str(path),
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
    connection.commit()


def completed_product_ids(
    connection: sqlite3.Connection,
    stage: str,
) -> set[str]:
    rows = connection.execute(
        "SELECT product_id FROM pipeline_state WHERE stage = ?",
        (stage,),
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
        ON CONFLICT(stage, product_id)
        DO UPDATE SET completed_at = excluded.completed_at
        """,
        (stage, product_id, completed_at or datetime.now(UTC)),
    )


@contextmanager
def transaction(connection: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Commit a unit of work or roll it back on failure."""

    try:
        yield connection
    except BaseException:
        connection.rollback()
        raise
    else:
        connection.commit()


def horizons_state_at(
    time: datetime,
    *,
    connection: sqlite3.Connection | None = None,
    db_path: Path | str = config.DB_PATH,
) -> tuple[HorizonsVector | None, str | None]:
    """Linearly interpolate the Saturn-relative state at ``time``."""

    if time.tzinfo is None:
        raise ValueError("interpolation time must be timezone-aware")
    query_time = time.astimezone(UTC)
    owns_connection = connection is None
    conn = connection or connect(db_path)
    try:
        try:
            before = conn.execute(
                """
                SELECT time, x_km, y_km, z_km, vx_km_s, vy_km_s, vz_km_s
                FROM horizons_state
                WHERE time <= ?
                ORDER BY time DESC
                LIMIT 1
                """,
                (query_time,),
            ).fetchone()
            after = conn.execute(
                """
                SELECT time, x_km, y_km, z_km, vx_km_s, vy_km_s, vz_km_s
                FROM horizons_state
                WHERE time >= ?
                ORDER BY time ASC
                LIMIT 1
                """,
                (query_time,),
            ).fetchone()
        except sqlite3.OperationalError:
            return None, "Horizons state is unavailable; run the horizons stage"

        if before is None or after is None:
            limits = conn.execute(
                "SELECT MIN(time) AS start, MAX(time) AS end FROM horizons_state"
            ).fetchone()
            if limits is None or limits["start"] is None:
                return None, "Horizons state table is empty"
            start = _coerce_datetime(limits["start"])
            end = _coerce_datetime(limits["end"])
            return (
                None,
                f"{query_time.isoformat()} is outside Horizons coverage "
                f"[{start.isoformat()}, {end.isoformat()}]",
            )

        fields = ("x_km", "y_km", "z_km", "vx_km_s", "vy_km_s", "vz_km_s")
        if before["time"] == after["time"]:
            return HorizonsVector(*(float(before[field]) for field in fields)), None

        interval = (after["time"] - before["time"]).total_seconds()
        fraction = (query_time - before["time"]).total_seconds() / interval
        values = (
            float(before[field])
            + fraction * (float(after[field]) - float(before[field]))
            for field in fields
        )
        return HorizonsVector(*values), None
    finally:
        if owns_connection:
            conn.close()


def _coerce_datetime(value: datetime | str) -> datetime:
    if isinstance(value, datetime):
        return value
    return _convert_datetime(value.encode())
