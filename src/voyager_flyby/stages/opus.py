import json
import os
import time
from typing import Any, List

import requests

import voyager_flyby.config as config
from voyager_flyby.db import is_stage_completed, mark_stage_completed
from voyager_flyby.pipeline import Stage


def find_key_recursive(d: Any, target_key: str) -> Any:
    """
    Recursively search for a key in a nested dictionary/list structure.
    """
    if isinstance(d, dict):
        if target_key in d:
            return d[target_key]
        for v in d.values():
            res = find_key_recursive(v, target_key)
            if res is not None:
                return res
    elif isinstance(d, list):
        for item in d:
            res = find_key_recursive(item, target_key)
            if res is not None:
                return res
    return None


class OPUSStage(Stage):
    @property
    def name(self) -> str:
        return "opus"

    @property
    def depends_on(self) -> List[str]:
        return ["ingest"]

    def run(self, conn) -> None:
        opus_dir = os.path.join(config.EXTERNAL_DIR, "opus")
        os.makedirs(opus_dir, exist_ok=True)

        # Get all used products
        rows = conn.execute("SELECT product_id FROM image_metadata WHERE is_used = 1").fetchall()
        if not rows:
            print("No used images found. Run QC first.")
            return

        print(f"Checking OPUS geometry for {len(rows)} products...")

        for row in rows:
            product_id = row["product_id"]
            json_path = os.path.join(opus_dir, f"{product_id}.json")

            is_done = is_stage_completed(conn, "opus", product_id) and os.path.exists(json_path)
            if is_done:
                continue

            print(f"Fetching OPUS geometry for {product_id}...")

            # Fetch step (skip if already on disk, else call API)
            raw_json = None
            if os.path.exists(json_path):
                with open(json_path, "r") as f:
                    raw_json = f.read()
            else:
                # Query OPUS metadata API
                # Try direct observation metadata query first
                # Ring obs id for Voyager: e.g. vg-iss-n-s-c1636936
                # Wait, OPUS obs id is lowercase and has some prefix.
                # Often the URL is: https://tools.pds-rings.seti.org/opus/api/metadata/[product_id].json
                # Or query by file name:
                url = f"https://tools.pds-rings.seti.org/opus/api/metadata.json?primaryfilespec=*{product_id}*"

                retries = 3
                for attempt in range(retries):
                    try:
                        resp = requests.get(url, timeout=10)
                        if resp.status_code == 200:
                            raw_json = resp.text
                            # Save to disk
                            with open(json_path, "w") as f:
                                f.write(raw_json)
                            break
                        else:
                            print(f"  Attempt {attempt + 1} failed with status {resp.status_code}")
                    except Exception as e:
                        print(f"  Attempt {attempt + 1} encountered error: {e}")
                    time.sleep(1)

                if raw_json is None:
                    # Let's write an empty placeholder or raise an error?
                    # The build spec: "Any unrecoverable error ... fails the whole stage and stops the run."
                    # But for network, if OPUS is down or no internet, we might want to fail the stage.
                    raise RuntimeError(
                        f"Failed to fetch OPUS metadata for {product_id} after {retries} retries."
                    )

            # Parse-and-load step
            try:
                data = json.loads(raw_json)
            except Exception as e:
                raise RuntimeError(f"Corrupt JSON in {json_path}: {e}")

            # Extract fields with recursive backup searches
            # Maps database column names to their alternative OPUS response field names
            phase = find_key_recursive(data, "phase1") or find_key_recursive(data, "phase_angle")
            lat = find_key_recursive(
                data, "sub_observer_planetographic_latitude1"
            ) or find_key_recursive(data, "sub_spacecraft_latitude")
            lon = find_key_recursive(data, "sub_observer_iau_longitude1") or find_key_recursive(
                data, "sub_spacecraft_longitude"
            )
            dist = find_key_recursive(data, "ring_center_distance") or find_key_recursive(
                data, "ring_intercept_distance"
            )

            # Convert to float or leave None
            phase = float(phase) if phase is not None else None
            lat = float(lat) if lat is not None else None
            lon = float(lon) if lon is not None else None
            dist = float(dist) if dist is not None else None

            # Upsert inside a per-product transaction
            conn.execute("BEGIN TRANSACTION;")
            try:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO opus_geometry (
                        product_id, phase_angle_deg, sub_spacecraft_latitude_deg,
                        sub_spacecraft_longitude_deg, ring_intercept_distance_km, opus_json
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (product_id, phase, lat, lon, dist, raw_json),
                )
                mark_stage_completed(conn, "opus", product_id)
                conn.execute("COMMIT;")
            except Exception as e:
                conn.execute("ROLLBACK;")
                raise e

        print("OPUS stage complete.")
