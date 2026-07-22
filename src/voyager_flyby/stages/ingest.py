import json
import os
import pickle
import tarfile
from typing import List

import voyager_flyby.config as config
from voyager_flyby.db import is_stage_completed, mark_stage_completed
from voyager_flyby.io.pvl import parse_pvl
from voyager_flyby.io.vicar import decode_vicar
from voyager_flyby.pipeline import Stage


class IngestStage(Stage):
    @property
    def name(self) -> str:
        return "ingest"

    @property
    def depends_on(self) -> List[str]:
        return []

    def run(self, conn) -> None:
        # Create output directories if missing
        os.makedirs(config.IMAGES_DIR, exist_ok=True)
        os.makedirs(os.path.dirname(config.DB_PATH), exist_ok=True)

        # Scan source files
        if not os.path.exists(config.SOURCE_FILES_DIR):
            raise FileNotFoundError(
                f"Source files directory '{config.SOURCE_FILES_DIR}' not found."
            )

        tar_files = [
            os.path.join(config.SOURCE_FILES_DIR, f)
            for f in os.listdir(config.SOURCE_FILES_DIR)
            if f.endswith(".tar.gz")
        ]

        if not tar_files:
            print("Warning: No .tar.gz archives found in source_files/.")
            return

        for tar_path in sorted(tar_files):
            print(f"Processing archive: {tar_path}")
            with tarfile.open(tar_path, "r:gz") as tar:
                # We do this in two passes for members.
                # First, find all LBL files
                members = tar.getmembers()
                lbl_members = [m for m in members if m.isfile() and m.name.upper().endswith(".LBL")]

                for lbl_member in lbl_members:
                    # 1. Stream the label file and parse it
                    f_lbl = tar.extractfile(lbl_member)
                    if not f_lbl:
                        raise RuntimeError(
                            f"Could not extract label file {lbl_member.name} from {tar_path}"
                        )

                    lbl_text = f_lbl.read().decode("utf-8", errors="ignore")

                    try:
                        pvl_dict = parse_pvl(lbl_text)
                    except Exception as e:
                        raise RuntimeError(f"Failed to parse PVL in label {lbl_member.name}: {e}")

                    # Filter: INSTRUMENT_NAME must be NA or WA
                    instrument = pvl_dict.get("INSTRUMENT_NAME")
                    if instrument not in (config.INSTRUMENT_NA, config.INSTRUMENT_WA):
                        continue

                    # Filter: Base name must end in _GEOMED
                    base_name = os.path.splitext(os.path.basename(lbl_member.name))[0]
                    if not base_name.upper().endswith("_GEOMED"):
                        continue

                    product_id = pvl_dict.get("PRODUCT_ID")
                    if not product_id:
                        raise ValueError(f"PRODUCT_ID missing in label {lbl_member.name}")

                    # Check if already ingested and pickle exists
                    pickle_path = os.path.join(config.IMAGES_DIR, f"{product_id}.pkl")
                    if is_stage_completed(conn, "ingest", product_id) and os.path.exists(
                        pickle_path
                    ):
                        continue

                    print(f"Ingesting product: {product_id}")

                    # 2. Extract corresponding IMG file
                    # Find IMG file matching the exact relative directory and base name
                    dir_name = os.path.dirname(lbl_member.name)
                    img_name_upper = f"{base_name.upper()}.IMG"

                    # Search for the img member
                    img_member = None
                    for m in members:
                        if (
                            m.isfile()
                            and os.path.dirname(m.name) == dir_name
                            and os.path.basename(m.name).upper() == img_name_upper
                        ):
                            img_member = m
                            break

                    if not img_member:
                        raise RuntimeError(
                            f"Matching image file for {lbl_member.name} not found in {tar_path}"
                        )

                    f_img = tar.extractfile(img_member)
                    if not f_img:
                        raise RuntimeError(
                            f"Could not extract image file {img_member.name} from {tar_path}"
                        )

                    # Decode VICAR image
                    try:
                        image = decode_vicar(f_img)
                    except Exception as e:
                        raise RuntimeError(f"Failed to decode VICAR image {img_member.name}: {e}")

                    # Save pickle file using protocol 5
                    with open(pickle_path, "wb") as f_pick:
                        pickle.dump(image, f_pick, protocol=5)

                    # Prepare metadata dictionary
                    image_time = pvl_dict.get("IMAGE_TIME")
                    if isinstance(image_time, str):
                        # Should have been parsed, but as fallback
                        from voyager_flyby.io.pvl import parse_pvl_datetime

                        image_time = parse_pvl_datetime(image_time)

                    pvl_json_str = json.dumps(pvl_dict, default=str)

                    # Start transaction for this product
                    conn.execute("BEGIN TRANSACTION;")
                    try:
                        conn.execute(
                            """
                            INSERT OR REPLACE INTO image_metadata (
                                product_id, image_id, target_name, instrument_name, filter_name,
                                image_time, exposure_duration, scan_mode_id, gain_mode_id, edit_mode_id,
                                pvl_json, is_hand_flagged_bad, is_saturn_target, is_used
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, NULL)
                            """,
                            (
                                product_id,
                                pvl_dict.get("IMAGE_ID"),
                                pvl_dict.get("TARGET_NAME"),
                                instrument,
                                pvl_dict.get("FILTER_NAME"),
                                image_time,
                                pvl_dict.get("EXPOSURE_DURATION"),
                                pvl_dict.get("SCAN_MODE_ID"),
                                pvl_dict.get("GAIN_MODE_ID"),
                                pvl_dict.get("EDIT_MODE_ID"),
                                pvl_json_str,
                            ),
                        )
                        mark_stage_completed(conn, "ingest", product_id)
                        conn.execute("COMMIT;")
                    except Exception as e:
                        conn.execute("ROLLBACK;")
                        if os.path.exists(pickle_path):
                            os.remove(pickle_path)
                        raise e
