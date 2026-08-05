"""SQLite primitives shared by the Voyager processing stages.

State-writing helpers deliberately do not commit.  A stage can therefore write
its output and completion marker in the same :func:`transaction` block.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Collection, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from voyager_flyby import config

PIPELINE_STATE_SCHEMA = """
CREATE TABLE IF NOT EXISTS pipeline_state (
  stage        TEXT NOT NULL,
  product_id   TEXT NOT NULL,
  completed_at TIMESTAMP NOT NULL,
  PRIMARY KEY (stage, product_id)
)
"""

type HorizonsState = tuple[float, float, float, float, float, float]


def _as_utc(value: datetime) -> datetime:
    """Return an aware datetime normalized to UTC."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("SQLite timestamps must be timezone-aware")
    return value.astimezone(UTC)


def _adapt_datetime(value: datetime) -> str:
    """Serialize a datetime without discarding its UTC offset."""
    return _as_utc(value).isoformat()


def _convert_timestamp(raw: bytes) -> datetime:
    """Deserialize a SQLite ``TIMESTAMP`` as an aware UTC datetime."""
    text = raw.decode("utf-8")
    if text.endswith(("Z", "z")):
        text = f"{text[:-1]}+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as error:
        raise ValueError(f"invalid SQLite timestamp: {text!r}") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"SQLite timestamp is not timezone-aware: {text!r}")
    return parsed.astimezone(UTC)


sqlite3.register_adapter(datetime, _adapt_datetime)
sqlite3.register_converter("TIMESTAMP", _convert_timestamp)


def connect(path: str | Path | None = None) -> sqlite3.Connection:
    """Open a configured SQLite database and initialize shared schema.

    The containing directory is created for file-backed databases.  Returned
    rows support both positional and column-name access.
    """
    database = config.DB_PATH if path is None else path
    if not (isinstance(database, str) and database == ":memory:"):
        database = Path(database)
        database.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(
        database,
        detect_types=sqlite3.PARSE_DECLTYPES,
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    initialize_database(connection)
    return connection


def initialize_database(connection: sqlite3.Connection) -> None:
    """Create tables shared by every pipeline stage."""
    connection.execute(PIPELINE_STATE_SCHEMA)


@contextmanager
def transaction(connection: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Commit a unit of work, rolling it back when an exception escapes.

    Explicitly reject nesting so a helper cannot accidentally commit a stage's
    outer unit of work.  Callers already inside a transaction should issue SQL
    directly and let their existing transaction own the boundary.
    """
    if connection.in_transaction:
        raise RuntimeError("transaction() cannot be nested")
    connection.execute("BEGIN")
    try:
        yield connection
    except BaseException:
        connection.rollback()
        raise
    else:
        connection.commit()


def list_completed_product_ids(connection: sqlite3.Connection, stage: str) -> list[str]:
    """Return a stage's completed product IDs in deterministic order."""
    rows = connection.execute(
        "SELECT product_id FROM pipeline_state WHERE stage = ? ORDER BY product_id",
        (stage,),
    )
    return [row["product_id"] for row in rows]


def mark_complete(
    connection: sqlite3.Connection,
    stage: str,
    product_id: str,
    *,
    completed_at: datetime | None = None,
) -> None:
    """Insert or refresh one completion marker without committing it."""
    timestamp = datetime.now(UTC) if completed_at is None else _as_utc(completed_at)
    connection.execute(
        """
        INSERT INTO pipeline_state (stage, product_id, completed_at)
        VALUES (?, ?, ?)
        ON CONFLICT (stage, product_id)
        DO UPDATE SET completed_at = excluded.completed_at
        """,
        (stage, product_id, timestamp),
    )


def mark_stage_complete(
    connection: sqlite3.Connection,
    stage: str,
    *,
    completed_at: datetime | None = None,
) -> None:
    """Mark a stage-scoped operation complete using the empty product ID."""
    mark_complete(connection, stage, "", completed_at=completed_at)


def delete_completion_rows(
    connection: sqlite3.Connection,
    stage: str,
    product_id: str | None = None,
) -> int:
    """Delete and return the number of matching completion markers.

    ``product_id=None`` deletes every marker for the stage.  An explicit empty
    string targets the marker used by a stage-scoped operation.
    """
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


def count_completion(
    connection: sqlite3.Connection,
    stage: str,
    product_ids: Collection[str],
) -> tuple[int, int]:
    """Return ``(done, pending)`` for the distinct supplied input IDs."""
    inputs = set(product_ids)
    completed = set(list_completed_product_ids(connection, stage))
    done = len(inputs & completed)
    return done, len(inputs) - done


def horizons_state_at(
    connection: sqlite3.Connection, at: datetime
) -> tuple[HorizonsState | None, str | None]:
    """Return an exact or linearly interpolated Horizons state at ``at``.

    The stage that owns ``horizons_state`` creates the table.  This helper
    assumes that schema is present and only owns lookup/interpolation behavior.
    """
    requested = _as_utc(at)
    columns = "x_km, y_km, z_km, vx_km_s, vy_km_s, vz_km_s"
    lower = connection.execute(
        f"""
        SELECT time, {columns}
        FROM horizons_state
        WHERE time <= ?
        ORDER BY time DESC
        LIMIT 1
        """,
        (requested,),
    ).fetchone()
    upper = connection.execute(
        f"""
        SELECT time, {columns}
        FROM horizons_state
        WHERE time >= ?
        ORDER BY time ASC
        LIMIT 1
        """,
        (requested,),
    ).fetchone()

    if lower is None and upper is None:
        return None, "no Horizons state samples are available"
    if lower is None:
        coverage_start = upper["time"].isoformat()
        return (
            None,
            f"requested time {requested.isoformat()} is before Horizons coverage "
            f"starting at {coverage_start}",
        )
    if upper is None:
        coverage_end = lower["time"].isoformat()
        return (
            None,
            f"requested time {requested.isoformat()} is after Horizons coverage "
            f"ending at {coverage_end}",
        )

    lower_time = lower["time"]
    upper_time = upper["time"]
    if lower_time == upper_time:
        return _state_from_row(lower), None

    span_seconds = (upper_time - lower_time).total_seconds()
    fraction = (requested - lower_time).total_seconds() / span_seconds
    lower_state = _state_from_row(lower)
    upper_state = _state_from_row(upper)
    interpolated = tuple(
        start + fraction * (end - start)
        for start, end in zip(lower_state, upper_state, strict=True)
    )
    return interpolated, None


def _state_from_row(row: sqlite3.Row) -> HorizonsState:
    return (
        float(row["x_km"]),
        float(row["y_km"]),
        float(row["z_km"]),
        float(row["vx_km_s"]),
        float(row["vy_km_s"]),
        float(row["vz_km_s"]),
    )
