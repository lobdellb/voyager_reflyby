"""SQLite connection, schema, pipeline_state helpers, Horizons interpolation."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from voyager_flyby import config

# ---------------------------------------------------------------------------
# Timestamp adapters
# ---------------------------------------------------------------------------


def _adapt_datetime(val: datetime) -> str:
    if val.tzinfo is None:
        val = val.replace(tzinfo=UTC)
    else:
        val = val.astimezone(UTC)
    return val.isoformat()


def _convert_timestamp(val: bytes) -> datetime:
    text = val.decode("utf-8")
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


sqlite3.register_adapter(datetime, _adapt_datetime)
sqlite3.register_converter("TIMESTAMP", _convert_timestamp)


def connect(db_path: Path | str | None = None) -> sqlite3.Connection:
    """Open a connection with timestamp converters and foreign keys on."""
    path = Path(db_path) if db_path is not None else config.DB_PATH
    if path != Path(":memory:"):
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(
        str(path),
        detect_types=sqlite3.PARSE_DECLTYPES | sqlite3.PARSE_COLNAMES,
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def ensure_schema(conn: sqlite3.Connection) -> None:
    """Create all pipeline tables if they do not exist."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS pipeline_state (
            stage        TEXT NOT NULL,
            product_id   TEXT NOT NULL,
            completed_at TIMESTAMP NOT NULL,
            PRIMARY KEY (stage, product_id)
        );

        CREATE TABLE IF NOT EXISTS image_metadata (
            product_id           TEXT PRIMARY KEY,
            image_id             TEXT,
            target_name          TEXT,
            instrument_name      TEXT,
            filter_name          TEXT,
            image_time           TIMESTAMP,
            exposure_duration    REAL,
            scan_mode_id         TEXT,
            gain_mode_id         TEXT,
            edit_mode_id         TEXT,
            pvl_json             TEXT,
            image_lines          INTEGER,
            image_line_samples   INTEGER,
            is_hand_flagged_bad  INTEGER,
            is_saturn_target     INTEGER,
            has_image_time       INTEGER,
            is_expected_shape    INTEGER,
            is_used              INTEGER
        );

        CREATE TABLE IF NOT EXISTS opus_geometry (
            product_id                    TEXT PRIMARY KEY,
            phase_angle_deg               REAL,
            sub_spacecraft_latitude_deg   REAL,
            sub_spacecraft_longitude_deg  REAL,
            ring_intercept_distance_km    REAL,
            opus_json                     TEXT
        );

        CREATE TABLE IF NOT EXISTS horizons_state (
            time     TIMESTAMP PRIMARY KEY,
            x_km     REAL,
            y_km     REAL,
            z_km     REAL,
            vx_km_s  REAL,
            vy_km_s  REAL,
            vz_km_s  REAL
        );

        CREATE TABLE IF NOT EXISTS histogram_norm (
            product_id TEXT PRIMARY KEY,
            p01        REAL,
            p99        REAL
        );

        CREATE TABLE IF NOT EXISTS image_cog (
            product_id       TEXT PRIMARY KEY,
            cog_row          REAL,
            cog_col          REAL,
            cog_spread_px    REAL,
            cog_edge_dist_px REAL
        );
        """
    )
    conn.commit()


def utcnow() -> datetime:
    return datetime.now(UTC)


def mark_completed(
    conn: sqlite3.Connection,
    stage: str,
    product_id: str,
    when: datetime | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO pipeline_state (stage, product_id, completed_at)
        VALUES (?, ?, ?)
        ON CONFLICT(stage, product_id) DO UPDATE SET completed_at = excluded.completed_at
        """,
        (stage, product_id, when or utcnow()),
    )


def is_completed(conn: sqlite3.Connection, stage: str, product_id: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM pipeline_state WHERE stage = ? AND product_id = ?",
        (stage, product_id),
    ).fetchone()
    return row is not None


def completed_product_ids(conn: sqlite3.Connection, stage: str) -> set[str]:
    rows = conn.execute(
        "SELECT product_id FROM pipeline_state WHERE stage = ?",
        (stage,),
    ).fetchall()
    return {r["product_id"] for r in rows}


def clear_stage(
    conn: sqlite3.Connection,
    stage: str,
    product_id: str | None = None,
) -> int:
    """Delete pipeline_state rows. Returns number of rows deleted."""
    if product_id is None:
        cur = conn.execute("DELETE FROM pipeline_state WHERE stage = ?", (stage,))
    else:
        cur = conn.execute(
            "DELETE FROM pipeline_state WHERE stage = ? AND product_id = ?",
            (stage, product_id),
        )
    conn.commit()
    return cur.rowcount


def stage_counts(
    conn: sqlite3.Connection,
    stage: str,
    expected: int | None = None,
) -> dict[str, int]:
    """Return done count (and pending if expected given)."""
    done = conn.execute(
        "SELECT COUNT(*) AS n FROM pipeline_state WHERE stage = ?",
        (stage,),
    ).fetchone()["n"]
    out: dict[str, int] = {"done": done}
    if expected is not None:
        out["pending"] = max(0, expected - done)
        out["expected"] = expected
    return out


StateVector = tuple[float, float, float, float, float, float]


def horizons_state_at(
    conn: sqlite3.Connection,
    t: datetime,
) -> tuple[StateVector | None, str | None]:
    """Linear-interpolate Horizons state at time t.

    Returns (state, None) on success, or (None, reason) if unavailable.
    """
    if t.tzinfo is None:
        t = t.replace(tzinfo=UTC)
    else:
        t = t.astimezone(UTC)

    exact = conn.execute(
        "SELECT x_km, y_km, z_km, vx_km_s, vy_km_s, vz_km_s FROM horizons_state WHERE time = ?",
        (t,),
    ).fetchone()
    if exact is not None:
        return (
            (
                exact["x_km"],
                exact["y_km"],
                exact["z_km"],
                exact["vx_km_s"],
                exact["vy_km_s"],
                exact["vz_km_s"],
            ),
            None,
        )

    before = conn.execute(
        """
        SELECT time, x_km, y_km, z_km, vx_km_s, vy_km_s, vz_km_s
        FROM horizons_state WHERE time <= ? ORDER BY time DESC LIMIT 1
        """,
        (t,),
    ).fetchone()
    after = conn.execute(
        """
        SELECT time, x_km, y_km, z_km, vx_km_s, vy_km_s, vz_km_s
        FROM horizons_state WHERE time >= ? ORDER BY time ASC LIMIT 1
        """,
        (t,),
    ).fetchone()

    if before is None and after is None:
        return None, "horizons_state is empty"
    if before is None:
        return None, f"time {t.isoformat()} is before Horizons coverage"
    if after is None:
        return None, f"time {t.isoformat()} is after Horizons coverage"
    if before["time"] == after["time"]:
        return (
            (
                before["x_km"],
                before["y_km"],
                before["z_km"],
                before["vx_km_s"],
                before["vy_km_s"],
                before["vz_km_s"],
            ),
            None,
        )

    t0: datetime = before["time"]
    t1: datetime = after["time"]
    span = (t1 - t0).total_seconds()
    if span <= 0:
        return None, "invalid Horizons time span"
    alpha = (t - t0).total_seconds() / span

    def lerp(a: float, b: float) -> float:
        return a + alpha * (b - a)

    return (
        (
            lerp(before["x_km"], after["x_km"]),
            lerp(before["y_km"], after["y_km"]),
            lerp(before["z_km"], after["z_km"]),
            lerp(before["vx_km_s"], after["vx_km_s"]),
            lerp(before["vy_km_s"], after["vy_km_s"]),
            lerp(before["vz_km_s"], after["vz_km_s"]),
        ),
        None,
    )


def load_image_pickle(product_id: str, images_dir: Path | None = None) -> Any:
    """Load a pickled float32 ndarray for product_id."""
    import pickle

    path = (images_dir or config.IMAGES_DIR) / f"{product_id}.pkl"
    with open(path, "rb") as f:
        return pickle.load(f)


def save_image_pickle(product_id: str, array: Any, images_dir: Path | None = None) -> Path:
    import pickle

    directory = images_dir or config.IMAGES_DIR
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{product_id}.pkl"
    with open(path, "wb") as f:
        pickle.dump(array, f, protocol=5)
    return path
