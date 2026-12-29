"""Horizons state stage: fetch + parse-and-load, stage-scoped (single fetch).

Fetch: JPL Horizons state vectors for Voyager 1 relative to the Saturn
barycenter, at HORIZONS_CADENCE_MINUTES cadence, over the image_time span
padded by HORIZONS_PAD_DAYS. Raw response saved verbatim to
data/external/horizons/state.txt; the fetch is skipped when the file exists,
and a missing file overrides a "done" pipeline_state row.

Parse-and-load: the $$SOE..$$EOE CSV block is parsed into horizons_state
(time-indexed — the one table not keyed by product_id).

Timescale note: Horizons vector-table epochs are TDB. We store them as UTC
without correcting the ~52 s offset (1980) — negligible against the 10-minute
cadence and this pipeline's uses.

The pipeline_state row is ('horizons', '').
"""

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import requests

from voyager_flyby import config, db
from voyager_flyby.pipeline import LOCATION_REASON, STAGE_SCOPED, Stage

HORIZONS_API_URL = "https://ssd.jpl.nasa.gov/api/horizons.api"

# Horizons refuses responses over ~90k lines; stay comfortably under per request
MAX_ROWS_PER_REQUEST = 40_000

SCHEMA = """
CREATE TABLE IF NOT EXISTS horizons_state (
  time     TIMESTAMP PRIMARY KEY,
  x_km     REAL,
  y_km     REAL,
  z_km     REAL,
  vx_km_s  REAL,
  vy_km_s  REAL,
  vz_km_s  REAL
)
"""


def parse_vector_table(raw: str) -> list[tuple[datetime, float, float, float, float, float, float]]:
    """Parse a Horizons CSV vector table (VEC_TABLE=2: JDTDB, date, x, y, z, vx, vy, vz)."""
    rows = []
    in_block = False
    for line in raw.splitlines():
        line = line.strip()
        if line == "$$SOE":
            in_block = True
            continue
        if line == "$$EOE":
            in_block = False
            continue
        if not in_block or not line:
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 8:
            raise ValueError(f"unparseable Horizons vector line: {line!r}")
        # parts[1] like "A.D. 1980-Aug-22 00:00:00.0000 TDB"
        cal = parts[1].removeprefix("A.D.").removesuffix("TDB").strip()
        t = datetime.strptime(cal, "%Y-%b-%d %H:%M:%S.%f").replace(tzinfo=UTC)
        rows.append((t, *(float(p) for p in parts[2:8])))
    if not rows:
        raise ValueError("no $$SOE..$$EOE data block found in Horizons response")
    return rows


class HorizonsStage(Stage):
    name = "horizons"
    depends_on = ("ingest",)
    table = "horizons_state"
    expensive = True
    cost = "network: one JPL Horizons fetch"
    config_exclude = {"EXTERNAL_DIR": LOCATION_REASON}

    def __init__(self, external_dir: Path | None = None):
        base = Path(external_dir) if external_dir else config.EXTERNAL_DIR
        self.raw_file = base / "horizons" / "state.txt"

    def pending(self, conn: sqlite3.Connection) -> set[str]:
        """`{""}` unless the stage-scoped row exists and the raw file is on disk."""
        if "" in db.done_ids(conn, self.name) and self.raw_file.exists():
            return set()
        return {STAGE_SCOPED}

    def run(self, conn: sqlite3.Connection) -> None:
        conn.execute(SCHEMA)
        conn.commit()

        if "" in db.done_ids(conn, self.name) and self.raw_file.exists():
            print("[horizons] complete, skipping")
            return

        if not self.raw_file.exists():
            self._fetch(conn)
        self._load(conn, self.raw_file.read_text())
        self._coverage_check(conn)
        db.mark_done(conn, self.name, "")
        conn.commit()

    def _fetch(self, conn: sqlite3.Connection) -> None:
        span = conn.execute(
            'SELECT MIN(image_time) AS "lo [TIMESTAMP]", MAX(image_time) AS "hi [TIMESTAMP]"'
            " FROM image_metadata"
        ).fetchone()
        if span["lo"] is None:
            raise RuntimeError("no image_time values in image_metadata; run ingest first")
        pad = timedelta(days=config.HORIZONS_PAD_DAYS)
        start, stop = span["lo"] - pad, span["hi"] + pad

        # Horizons caps one response at ~90k lines; a multi-year image span at
        # 10-minute cadence exceeds that, so fetch in chunks and concatenate the
        # raw responses (the parser handles multiple $$SOE blocks; the loader
        # dedupes overlapping boundary rows).
        step = timedelta(minutes=config.HORIZONS_CADENCE_MINUTES)
        chunk = MAX_ROWS_PER_REQUEST * step
        parts: list[str] = []
        chunk_start = start
        while chunk_start < stop:
            chunk_stop = min(chunk_start + chunk, stop)
            print(f"[horizons] fetching {chunk_start.isoformat()} .. {chunk_stop.isoformat()}")
            parts.append(self._fetch_window(chunk_start, chunk_stop))
            chunk_start = chunk_stop + step

        self.raw_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.raw_file.with_suffix(".txt.tmp")
        tmp.write_text("\n".join(parts))
        tmp.rename(self.raw_file)

    def _fetch_window(self, start: datetime, stop: datetime) -> str:
        params = {
            "format": "text",
            "COMMAND": f"'{config.HORIZONS_TARGET_ID}'",
            "OBJ_DATA": "'NO'",
            "MAKE_EPHEM": "'YES'",
            "EPHEM_TYPE": "'VECTORS'",
            "CENTER": f"'@{config.HORIZONS_CENTER_ID}'",
            "START_TIME": f"'{start.strftime('%Y-%m-%d %H:%M')}'",
            "STOP_TIME": f"'{stop.strftime('%Y-%m-%d %H:%M')}'",
            "STEP_SIZE": f"'{config.HORIZONS_CADENCE_MINUTES}m'",
            "VEC_TABLE": "'2'",
            "OUT_UNITS": "'KM-S'",
            "CSV_FORMAT": "'YES'",
            "VEC_LABELS": "'NO'",
        }
        resp = requests.get(HORIZONS_API_URL, params=params, timeout=300)
        resp.raise_for_status()
        if "$$SOE" not in resp.text:
            raise RuntimeError(f"Horizons returned no data block:\n{resp.text[:2000]}")
        return resp.text

    def _load(self, conn: sqlite3.Connection, raw: str) -> None:
        rows = parse_vector_table(raw)
        conn.execute("DELETE FROM horizons_state")
        conn.executemany(
            "INSERT OR REPLACE INTO horizons_state"
            " (time, x_km, y_km, z_km, vx_km_s, vy_km_s, vz_km_s)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            rows,
        )
        n = conn.execute("SELECT COUNT(*) FROM horizons_state").fetchone()[0]
        print(f"[horizons] loaded {n} state vectors")

    def _coverage_check(self, conn: sqlite3.Connection) -> None:
        """Log (never fail on) image times outside the fetched range."""
        span = conn.execute(
            'SELECT MIN(time) AS "lo [TIMESTAMP]", MAX(time) AS "hi [TIMESTAMP]"'
            " FROM horizons_state"
        ).fetchone()
        outside = conn.execute(
            'SELECT COUNT(*) AS n, MIN(image_time) AS "lo [TIMESTAMP]",'
            ' MAX(image_time) AS "hi [TIMESTAMP]"'
            " FROM image_metadata WHERE image_time IS NOT NULL"
            " AND (image_time < ? OR image_time > ?)",
            (span["lo"], span["hi"]),
        ).fetchone()
        if outside["n"]:
            print(
                f"[horizons] WARNING: {outside['n']} image_time values fall outside the "
                f"fetched range [{span['lo']} .. {span['hi']}]; out-of-range span is "
                f"[{outside['lo']} .. {outside['hi']}]. Widen the fetch window if needed."
            )
        else:
            print("[horizons] coverage check: all image times inside the fetched range")
