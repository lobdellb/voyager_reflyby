"""SQLite connection, timestamp handling, pipeline_state helpers.

All timestamps are stored via a TIMESTAMP column declaration and
`detect_types=sqlite3.PARSE_DECLTYPES`: written as UTC-aware
`datetime.datetime`, read back as UTC-aware `datetime.datetime`.
"""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from voyager_flyby import config


def _adapt_datetime(dt: datetime) -> str:
    if dt.tzinfo is None:
        raise ValueError(f"naive datetime not allowed in the DB: {dt!r}")
    return dt.astimezone(UTC).isoformat()


def _convert_timestamp(raw: bytes) -> datetime:
    dt = datetime.fromisoformat(raw.decode("ascii"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


sqlite3.register_adapter(datetime, _adapt_datetime)
sqlite3.register_converter("TIMESTAMP", _convert_timestamp)


def connect(db_path: Path | str | None = None) -> sqlite3.Connection:
    """Open the cache DB (creating parent dirs) with type detection enabled."""
    path = Path(db_path) if db_path is not None else config.DB_PATH
    if path != Path(":memory:"):
        path.parent.mkdir(parents=True, exist_ok=True)
    # PARSE_COLNAMES so aggregates over TIMESTAMP columns can be annotated,
    # e.g. SELECT MIN(image_time) AS "lo [TIMESTAMP]" (expressions have no decltype)
    conn = sqlite3.connect(path, detect_types=sqlite3.PARSE_DECLTYPES | sqlite3.PARSE_COLNAMES)
    conn.row_factory = sqlite3.Row
    # a diagnostic notebook may read while a stage writes; wait, don't error
    conn.execute("PRAGMA busy_timeout = 30000")
    ensure_pipeline_state(conn)
    return conn


def ensure_pipeline_state(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS pipeline_state (
          stage        TEXT NOT NULL,
          product_id   TEXT NOT NULL,   -- '' (empty string) for stage-scoped state
          completed_at TIMESTAMP NOT NULL,
          PRIMARY KEY (stage, product_id)
        )
        """
    )


def done_ids(conn: sqlite3.Connection, stage: str) -> set[str]:
    """product_ids recorded complete for a stage ('' for stage-scoped stages)."""
    rows = conn.execute("SELECT product_id FROM pipeline_state WHERE stage = ?", (stage,))
    return {r["product_id"] for r in rows}


def mark_done(conn: sqlite3.Connection, stage: str, product_id: str = "") -> None:
    """Record completion. The caller owns the transaction (commit with the data write)."""
    conn.execute(
        "INSERT OR REPLACE INTO pipeline_state (stage, product_id, completed_at) VALUES (?, ?, ?)",
        (stage, product_id, datetime.now(UTC)),
    )


def clear_state(conn: sqlite3.Connection, stage: str, product_id: str | None = None) -> int:
    """Delete completion rows for a stage (all rows, or one product's). Commits."""
    if product_id is None:
        cur = conn.execute("DELETE FROM pipeline_state WHERE stage = ?", (stage,))
    else:
        cur = conn.execute(
            "DELETE FROM pipeline_state WHERE stage = ? AND product_id = ?",
            (stage, product_id),
        )
    conn.commit()
    return cur.rowcount


def horizons_state_at(
    conn: sqlite3.Connection, t: datetime
) -> tuple[tuple[float, float, float, float, float, float] | None, str | None]:
    """Linearly interpolated Voyager state at time t, from horizons_state.

    Returns (state, None) on success — state is (x, y, z, vx, vy, vz) —
    or (None, reason) if t falls outside the fetched range or no data exists.
    No stage calls this yet; it exists for later turns.
    """
    cols = "time, x_km, y_km, z_km, vx_km_s, vy_km_s, vz_km_s"
    before = conn.execute(
        f"SELECT {cols} FROM horizons_state WHERE time <= ? ORDER BY time DESC LIMIT 1", (t,)
    ).fetchone()
    after = conn.execute(
        f"SELECT {cols} FROM horizons_state WHERE time >= ? ORDER BY time ASC LIMIT 1", (t,)
    ).fetchone()
    if before is None and after is None:
        return None, "horizons_state is empty"
    if before is None:
        return None, f"{t.isoformat()} is before the fetched Horizons range"
    if after is None:
        return None, f"{t.isoformat()} is after the fetched Horizons range"

    fields = ("x_km", "y_km", "z_km", "vx_km_s", "vy_km_s", "vz_km_s")
    if before["time"] == after["time"]:
        return tuple(before[f] for f in fields), None
    span = (after["time"] - before["time"]).total_seconds()
    frac = (t - before["time"]).total_seconds() / span
    state = tuple(before[f] + frac * (after[f] - before[f]) for f in fields)
    return state, None


def assert_schema(conn, table: str, expected: str) -> None:
    """Fail immediately if an existing table's columns do not match `expected`.

    There are no migrations here -- a schema change means dropping the table and
    re-running -- and `CREATE TABLE IF NOT EXISTS` silently keeps the old shape.
    Without this check the mismatch surfaces at the first INSERT, which for a
    stage that measures before it writes is *after* all the work: registration
    lost a ten-minute sweep to a renamed column that way.

    `expected` is the stage's own comma-separated column list, so the check
    costs nothing to keep in step.
    """
    have = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
    if not have:
        return
    want = [c.strip().split()[-1] if " AS " in c else c.strip() for c in expected.split(",")]
    if have != want:
        raise RuntimeError(
            f"table {table!r} has columns {have} but this build expects {want}. "
            f"There are no migrations: drop the table and re-run "
            f"(DROP TABLE {table}; DELETE FROM pipeline_state WHERE stage=...)."
        )
