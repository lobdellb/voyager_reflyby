import datetime
import sqlite3
from typing import Dict, Optional, Tuple


# Adapter and converter for datetime.datetime
# We write UTC-aware datetime as ISO string and parse it back as UTC-aware datetime.
def adapt_datetime(dt: datetime.datetime) -> str:
    # Ensure it's UTC or convert it
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt.isoformat()


def convert_timestamp(val: bytes) -> datetime.datetime:
    val_str = val.decode("utf-8")
    dt = datetime.datetime.fromisoformat(val_str)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt


sqlite3.register_adapter(datetime.datetime, adapt_datetime)
sqlite3.register_converter("TIMESTAMP", convert_timestamp)
sqlite3.register_converter("timestamp", convert_timestamp)


def get_connection(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(
        db_path,
        detect_types=sqlite3.PARSE_DECLTYPES,
        isolation_level=None,  # We will manage transactions manually via BEGIN/COMMIT
    )
    conn.row_factory = sqlite3.Row
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    # Set journal mode to WAL for concurrency/robustness
    conn.execute("PRAGMA journal_mode=WAL;")

    conn.execute("""
    CREATE TABLE IF NOT EXISTS pipeline_state (
      stage        TEXT NOT NULL,
      product_id   TEXT NOT NULL,   -- '' for stage-scoped state
      completed_at TIMESTAMP NOT NULL,
      PRIMARY KEY (stage, product_id)
    );
    """)

    conn.execute("""
    CREATE TABLE IF NOT EXISTS image_metadata (
      product_id            TEXT PRIMARY KEY,
      image_id              TEXT,
      target_name           TEXT,
      instrument_name       TEXT,
      filter_name           TEXT,
      image_time            TIMESTAMP,
      exposure_duration      REAL,
      scan_mode_id          TEXT,
      gain_mode_id          TEXT,
      edit_mode_id          TEXT,
      pvl_json              TEXT,
      is_hand_flagged_bad   INTEGER,
      is_saturn_target      INTEGER,
      is_used               INTEGER
    );
    """)

    conn.execute("""
    CREATE TABLE IF NOT EXISTS opus_geometry (
      product_id                    TEXT PRIMARY KEY,
      phase_angle_deg               REAL,
      sub_spacecraft_latitude_deg   REAL,
      sub_spacecraft_longitude_deg  REAL,
      ring_intercept_distance_km    REAL,
      opus_json                     TEXT
    );
    """)

    conn.execute("""
    CREATE TABLE IF NOT EXISTS horizons_state (
      time       TIMESTAMP PRIMARY KEY,
      x_km       REAL,
      y_km       REAL,
      z_km       REAL,
      vx_km_s    REAL,
      vy_km_s    REAL,
      vz_km_s    REAL
    );
    """)

    conn.execute("""
    CREATE TABLE IF NOT EXISTS histogram_norm (
      product_id TEXT PRIMARY KEY,
      p01        REAL,
      p99        REAL
    );
    """)

    conn.execute("""
    CREATE TABLE IF NOT EXISTS image_cog (
      product_id        TEXT PRIMARY KEY,
      cog_row           REAL,
      cog_col           REAL,
      cog_spread_px     REAL,
      cog_edge_dist_px  REAL
    );
    """)


def is_stage_completed(conn: sqlite3.Connection, stage: str, product_id: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM pipeline_state WHERE stage = ? AND product_id = ?", (stage, product_id)
    ).fetchone()
    return row is not None


def mark_stage_completed(conn: sqlite3.Connection, stage: str, product_id: str) -> None:
    now = datetime.datetime.now(datetime.timezone.utc)
    conn.execute(
        """
        INSERT OR REPLACE INTO pipeline_state (stage, product_id, completed_at)
        VALUES (?, ?, ?)
        """,
        (stage, product_id, now),
    )


def clear_pipeline_state(
    conn: sqlite3.Connection, stage: str, product_id: Optional[str] = None
) -> int:
    """
    Deletes rows from pipeline_state for the given stage.
    If product_id is None, clears all products for that stage.
    Returns the number of deleted rows.
    """
    if product_id is None:
        cursor = conn.execute("DELETE FROM pipeline_state WHERE stage = ?", (stage,))
    else:
        cursor = conn.execute(
            "DELETE FROM pipeline_state WHERE stage = ? AND product_id = ?", (stage, product_id)
        )
    return cursor.rowcount


def horizons_state_at(
    conn: sqlite3.Connection, t: datetime.datetime
) -> Tuple[Optional[Dict[str, float]], Optional[str]]:
    """
    Returns interpolated Horizons coordinates and velocities at time t (UTC-aware).
    Returns (state_dict, None) on success, or (None, reason) if outside bounds.
    """
    if t.tzinfo is None:
        t = t.replace(tzinfo=datetime.timezone.utc)

    # Find the closest state at or before t
    before = conn.execute(
        "SELECT time, x_km, y_km, z_km, vx_km_s, vy_km_s, vz_km_s FROM horizons_state WHERE time <= ? ORDER BY time DESC LIMIT 1",
        (t,),
    ).fetchone()

    # Find the closest state at or after t
    after = conn.execute(
        "SELECT time, x_km, y_km, z_km, vx_km_s, vy_km_s, vz_km_s FROM horizons_state WHERE time >= ? ORDER BY time ASC LIMIT 1",
        (t,),
    ).fetchone()

    if not before or not after:
        return None, "Time out of fetched horizons range bounds"

    t1 = before["time"]
    t2 = after["time"]

    if t1 == t2 or t1 == t:
        return {
            "x_km": before["x_km"],
            "y_km": before["y_km"],
            "z_km": before["z_km"],
            "vx_km_s": before["vx_km_s"],
            "vy_km_s": before["vy_km_s"],
            "vz_km_s": before["vz_km_s"],
        }, None

    if t2 == t:
        return {
            "x_km": after["x_km"],
            "y_km": after["y_km"],
            "z_km": after["z_km"],
            "vx_km_s": after["vx_km_s"],
            "vy_km_s": after["vy_km_s"],
            "vz_km_s": after["vz_km_s"],
        }, None

    total_dt = (t2 - t1).total_seconds()
    dt = (t - t1).total_seconds()

    if total_dt == 0:
        f = 0.0
    else:
        f = dt / total_dt

    state = {}
    for col in ["x_km", "y_km", "z_km", "vx_km_s", "vy_km_s", "vz_km_s"]:
        v1 = before[col]
        v2 = after[col]
        state[col] = v1 + f * (v2 - v1)

    return state, None
