import datetime
import os
import re
from typing import List

import requests

import voyager_flyby.config as config
from voyager_flyby.db import is_stage_completed, mark_stage_completed
from voyager_flyby.pipeline import Stage

MONTH_MAP = {
    "Jan": 1,
    "Feb": 2,
    "Mar": 3,
    "Apr": 4,
    "May": 5,
    "Jun": 6,
    "Jul": 7,
    "Aug": 8,
    "Sep": 9,
    "Oct": 10,
    "Nov": 11,
    "Dec": 12,
}


class HorizonsStage(Stage):
    @property
    def name(self) -> str:
        return "horizons"

    @property
    def depends_on(self) -> List[str]:
        return ["ingest"]

    def run(self, conn) -> None:
        horizons_dir = os.path.join(config.EXTERNAL_DIR, "horizons")
        os.makedirs(horizons_dir, exist_ok=True)
        txt_path = os.path.join(horizons_dir, "state.txt")

        # Check if already completed and file exists
        if is_stage_completed(conn, "horizons", "") and os.path.exists(txt_path):
            print("Horizons state already loaded.")
            return

        # Query min and max image time to establish the bounds
        times_row = conn.execute(
            "SELECT MIN(image_time) as min_t, MAX(image_time) as max_t FROM image_metadata"
        ).fetchone()
        if not times_row or not times_row["min_t"]:
            print("No images found in image_metadata to establish time boundaries.")
            return

        # Custom timestamp converter parses to datetime (aware)
        min_time = times_row["min_t"]
        max_time = times_row["max_t"]

        if isinstance(min_time, str):
            min_time = datetime.datetime.fromisoformat(min_time)
            if min_time.tzinfo is None:
                min_time = min_time.replace(tzinfo=datetime.timezone.utc)
        if isinstance(max_time, str):
            max_time = datetime.datetime.fromisoformat(max_time)
            if max_time.tzinfo is None:
                max_time = max_time.replace(tzinfo=datetime.timezone.utc)

        # Pad bounds by Pad Days
        start_time = min_time - datetime.timedelta(days=config.HORIZONS_PAD_DAYS)
        stop_time = max_time + datetime.timedelta(days=config.HORIZONS_PAD_DAYS)

        print(f"Horizons date span: {start_time.isoformat()} to {stop_time.isoformat()}")

        raw_text = None
        if os.path.exists(txt_path):
            with open(txt_path, "r") as f:
                raw_text = f.read()
        else:
            # Format times for API: YYYY-MM-DD HH:MM:SS (Horizons accepts this)
            start_str = start_time.strftime("%Y-%m-%d %H:%M:%S")
            stop_str = stop_time.strftime("%Y-%m-%d %H:%M:%S")

            # Horizons REST API query
            url = "https://ssd-api.jpl.nasa.gov/horizons.api"
            params = {
                "format": "json",
                "COMMAND": f"'{config.HORIZONS_TARGET_ID}'",  # Voyager 1: '-31'
                "CENTER": f"'@{config.HORIZONS_CENTER_ID}'",  # Saturn barycenter: '@6'
                "MAKE_EPHEM": "YES",
                "EPHEM_TYPE": "VECTORS",
                "START_TIME": f"'{start_str}'",
                "STOP_TIME": f"'{stop_str}'",
                "STEP_SIZE": f"'{config.HORIZONS_CADENCE_MINUTES}m'",
                "OUT_SUITE": "GPS",
                "VEC_TABLE": "3",  # Output position and velocity vectors (X, Y, Z, VX, VY, VZ)
                "REF_SYSTEM": "J2000",
                "REF_PLANE": "FRAME",
                "CSV_FORMAT": "NO",
            }

            print("Fetching Horizons vectors from JPL...")
            retries = 3
            for attempt in range(retries):
                try:
                    resp = requests.get(url, params=params, timeout=15)
                    if resp.status_code == 200:
                        data = resp.json()
                        raw_text = data.get("result", "")
                        with open(txt_path, "w") as f:
                            f.write(raw_text)
                        break
                    else:
                        print(f"  Attempt {attempt + 1} failed with status {resp.status_code}")
                except Exception as e:
                    print(f"  Attempt {attempt + 1} failed: {e}")

            if raw_text is None:
                raise RuntimeError("Failed to fetch JPL Horizons state vectors after retries.")

        # Parse step
        print("Parsing Horizons vector file...")
        lines = raw_text.splitlines()

        in_ephemeris = False
        curr_time = None
        coords = {}
        records = []

        for line in lines:
            if "$$SOE" in line:
                in_ephemeris = True
                continue
            if "$$EOE" in line:
                in_ephemeris = False
                break
            if not in_ephemeris:
                continue

            # Check for date line: A.D. 1980-Nov-01 00:00:00.0000 TDB
            date_match = re.search(
                r"A\.D\.\s+(\d{4})-([A-Za-z]{3})-(\d{2})\s+(\d{2}):(\d{2}):(\d{2})", line
            )
            if date_match:
                yr, mo_str, dy, hr, mn, sc = date_match.groups()
                curr_time = datetime.datetime(
                    int(yr),
                    MONTH_MAP[mo_str],
                    int(dy),
                    int(hr),
                    int(mn),
                    int(sc),
                    tzinfo=datetime.timezone.utc,
                )
                coords = {}
                continue

            # Check for coordinate lines
            pos_match = re.search(
                r"X\s*=\s*([\d.+\-eE]+)\s+Y\s*=\s*([\d.+\-eE]+)\s+Z\s*=\s*([\d.+\-eE]+)", line
            )
            if pos_match:
                coords["x"] = float(pos_match.group(1))
                coords["y"] = float(pos_match.group(2))
                coords["z"] = float(pos_match.group(3))

            vel_match = re.search(
                r"V[Xx]\s*=\s*([\d.+\-eE]+)\s+V[Yy]\s*=\s*([\d.+\-eE]+)\s+V[Zz]\s*=\s*([\d.+\-eE]+)",
                line,
            )
            if vel_match:
                coords["vx"] = float(vel_match.group(1))
                coords["vy"] = float(vel_match.group(2))
                coords["vz"] = float(vel_match.group(3))

            if curr_time and len(coords) == 6:
                records.append(
                    (
                        curr_time,
                        coords["x"],
                        coords["y"],
                        coords["z"],
                        coords["vx"],
                        coords["vy"],
                        coords["vz"],
                    )
                )
                curr_time = None
                coords = {}

        if not records:
            raise ValueError("No ephemeris vectors parsed from Horizons file.")

        print(f"Loaded {len(records)} Horizons vectors. Upserting into DB...")

        # Bulk upsert inside transaction
        conn.execute("BEGIN TRANSACTION;")
        try:
            conn.executemany(
                """
                INSERT OR REPLACE INTO horizons_state (time, x_km, y_km, z_km, vx_km_s, vy_km_s, vz_km_s)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                records,
            )
            mark_stage_completed(conn, "horizons", "")
            conn.execute("COMMIT;")
        except Exception as e:
            conn.execute("ROLLBACK;")
            raise e

        # Coverage check
        bounds_row = conn.execute(
            "SELECT MIN(time) as min_t, MAX(time) as max_t FROM horizons_state"
        ).fetchone()
        h_min = bounds_row["min_t"]
        h_max = bounds_row["max_t"]

        if isinstance(h_min, str):
            h_min = datetime.datetime.fromisoformat(h_min)
            if h_min.tzinfo is None:
                h_min = h_min.replace(tzinfo=datetime.timezone.utc)
        if isinstance(h_max, str):
            h_max = datetime.datetime.fromisoformat(h_max)
            if h_max.tzinfo is None:
                h_max = h_max.replace(tzinfo=datetime.timezone.utc)

        outside_count_row = conn.execute(
            "SELECT COUNT(*) as cnt FROM image_metadata WHERE image_time < ? OR image_time > ?",
            (h_min, h_max),
        ).fetchone()

        outside_count = outside_count_row["cnt"]
        if outside_count > 0:
            print(
                f"Warning: {outside_count} image times fall outside fetched Horizons range [{h_min}, {h_max}]."
            )
        else:
            print("Horizons coverage check passed successfully.")
