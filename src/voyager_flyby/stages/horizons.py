"""Horizons state stage: fetch + parse-and-load (stage-scoped)."""

from __future__ import annotations

import logging
import re
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import requests

from voyager_flyby import config, db
from voyager_flyby.pipeline import register_stage

logger = logging.getLogger(__name__)

STAGE = "horizons"
STAGE_PRODUCT_ID = ""


def horizons_raw_path(external_dir: Path | None = None) -> Path:
    ext = Path(external_dir) if external_dir else config.EXTERNAL_DIR
    return ext / "horizons" / "state.txt"


def build_horizons_query(
    start: datetime,
    stop: datetime,
    *,
    cadence_minutes: int = config.HORIZONS_CADENCE_MINUTES,
    target: int = config.HORIZONS_TARGET_ID,
    center: int = config.HORIZONS_CENTER_ID,
) -> dict[str, str]:
    def fmt(dt: datetime) -> str:
        dt = dt.astimezone(UTC)
        return dt.strftime("%Y-%m-%d %H:%M")

    step = f"{cadence_minutes}m"
    return {
        "format": "text",
        "COMMAND": str(target),
        "OBJ_DATA": "NO",
        "MAKE_EPHEM": "YES",
        "EPHEM_TYPE": "VECTORS",
        "CENTER": f"@{center}",
        "START_TIME": fmt(start),
        "STOP_TIME": fmt(stop),
        "STEP_SIZE": step,
        "VEC_TABLE": "3",
        "REF_SYSTEM": "ICRF",
        "REF_PLANE": "FRAME",
        "VEC_CORR": "NONE",
        "OUT_UNITS": "KM-S",
        "CSV_FORMAT": "YES",
        "VEC_LABELS": "YES",
        "QUANTITIES": "1",
    }


def fetch_horizons_text(
    start: datetime,
    stop: datetime,
    *,
    session: requests.Session | None = None,
    url: str = config.HORIZONS_API_URL,
) -> str:
    sess = session or requests.Session()
    params = build_horizons_query(start, stop)
    resp = sess.get(url, params=params, timeout=120)
    resp.raise_for_status()
    return resp.text


_SOE = re.compile(r"\$\$SOE")
_EOE = re.compile(r"\$\$EOE")


def parse_horizons_vectors(text: str) -> list[dict]:
    """Parse Horizons CSV vector table between $$SOE and $$EOE.

    Expected CSV columns (with labels): JDTDB, Calendar, X, Y, Z, VX, VY, VZ, ...
    """
    lines = text.splitlines()
    start = None
    end = None
    for i, line in enumerate(lines):
        if _SOE.search(line):
            start = i + 1
        elif _EOE.search(line) and start is not None:
            end = i
            break
    if start is None or end is None:
        raise ValueError("Horizons response missing $$SOE/$$EOE markers")

    rows: list[dict] = []
    for line in lines[start:end]:
        line = line.strip()
        if not line or line.startswith("$$"):
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 8:
            # try whitespace-separated
            parts = line.split()
            if len(parts) < 8:
                continue
            # non-CSV: JD, date parts..., X Y Z VX VY VZ
            # skip for simplicity if not CSV
            continue
        # CSV: JDTDB, calendar date, X, Y, Z, VX, VY, VZ
        cal = parts[1]
        try:
            t = _parse_horizons_calendar(cal)
            x, y, z = float(parts[2]), float(parts[3]), float(parts[4])
            vx, vy, vz = float(parts[5]), float(parts[6]), float(parts[7])
        except (ValueError, IndexError):
            continue
        rows.append(
            {
                "time": t,
                "x_km": x,
                "y_km": y,
                "z_km": z,
                "vx_km_s": vx,
                "vy_km_s": vy,
                "vz_km_s": vz,
            }
        )
    return rows


def _parse_horizons_calendar(cal: str) -> datetime:
    """Parse Horizons calendar strings like '1980-Nov-12 00:00:00.000'."""
    cal = cal.strip().strip('"')
    # Try ISO first
    for candidate in (cal, cal.replace("A.D. ", "").strip()):
        try:
            # 1980-Nov-12 00:00:00.000
            dt = datetime.strptime(candidate[:20], "%Y-%b-%d %H:%M:%S")
            return dt.replace(tzinfo=UTC)
        except ValueError:
            pass
        try:
            dt = datetime.fromisoformat(candidate.replace(" ", "T")[:19])
            return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
        except ValueError:
            pass
    raise ValueError(f"cannot parse Horizons calendar date: {cal!r}")


def image_time_window(
    conn: sqlite3.Connection,
    *,
    pad_days: int = config.HORIZONS_PAD_DAYS,
) -> tuple[datetime, datetime] | None:
    row = conn.execute(
        """
        SELECT MIN(image_time) AS tmin, MAX(image_time) AS tmax
        FROM image_metadata
        WHERE image_time IS NOT NULL
        """
    ).fetchone()
    if row is None or row["tmin"] is None or row["tmax"] is None:
        return None
    tmin: datetime = row["tmin"]
    tmax: datetime = row["tmax"]
    if tmin.tzinfo is None:
        tmin = tmin.replace(tzinfo=UTC)
    if tmax.tzinfo is None:
        tmax = tmax.replace(tzinfo=UTC)
    pad = timedelta(days=pad_days)
    return tmin - pad, tmax + pad


@register_stage(STAGE, depends_on=("ingest",), stage_scoped=True)
def run(
    conn: sqlite3.Connection,
    *,
    external_dir: Path | None = None,
    fetch: bool = True,
    session: requests.Session | None = None,
    raw_text: str | None = None,
) -> dict:
    db.ensure_schema(conn)

    if db.is_completed(conn, STAGE, STAGE_PRODUCT_ID) and raw_text is None:
        # Still allow re-parse if raw file exists but table empty? Spec: skip if done.
        n = conn.execute("SELECT COUNT(*) AS n FROM horizons_state").fetchone()["n"]
        if n > 0:
            logger.info("horizons already complete (%d rows)", n)
            return {"skipped": True, "rows": n}

    path = horizons_raw_path(external_dir)
    path.parent.mkdir(parents=True, exist_ok=True)

    if raw_text is not None:
        text = raw_text
        path.write_text(text, encoding="utf-8")
    elif path.is_file():
        text = path.read_text(encoding="utf-8")
    elif fetch:
        window = image_time_window(conn)
        if window is None:
            logger.warning("no image_time values; skipping Horizons fetch")
            db.mark_completed(conn, STAGE, STAGE_PRODUCT_ID)
            conn.commit()
            return {"skipped": True, "reason": "no image times"}
        start, stop = window
        text = fetch_horizons_text(start, stop, session=session)
        path.write_text(text, encoding="utf-8")
    else:
        raise FileNotFoundError(f"no Horizons raw file at {path} and fetch=False")

    vectors = parse_horizons_vectors(text)
    conn.execute("DELETE FROM horizons_state")
    for v in vectors:
        conn.execute(
            """
            INSERT INTO horizons_state (time, x_km, y_km, z_km, vx_km_s, vy_km_s, vz_km_s)
            VALUES (:time, :x_km, :y_km, :z_km, :vx_km_s, :vy_km_s, :vz_km_s)
            """,
            v,
        )

    # Coverage check
    null_times = conn.execute(
        "SELECT COUNT(*) AS n FROM image_metadata WHERE image_time IS NULL"
    ).fetchone()["n"]
    if vectors:
        tmin = min(v["time"] for v in vectors)
        tmax = max(v["time"] for v in vectors)
        out_of_range = conn.execute(
            """
            SELECT COUNT(*) AS n FROM image_metadata
            WHERE image_time IS NOT NULL
              AND (image_time < ? OR image_time > ?)
            """,
            (tmin, tmax),
        ).fetchone()["n"]
    else:
        out_of_range = conn.execute(
            "SELECT COUNT(*) AS n FROM image_metadata WHERE image_time IS NOT NULL"
        ).fetchone()["n"]
        tmin = tmax = None

    if out_of_range or null_times:
        logger.warning(
            "horizons coverage: out_of_range=%d null_image_time=%d span=[%s, %s]",
            out_of_range,
            null_times,
            tmin,
            tmax,
        )

    db.mark_completed(conn, STAGE, STAGE_PRODUCT_ID)
    conn.commit()
    logger.info("horizons loaded %d vectors", len(vectors))
    return {
        "rows": len(vectors),
        "out_of_range": out_of_range,
        "null_image_time": null_times,
    }
