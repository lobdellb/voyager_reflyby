import json
import os
from typing import List

import voyager_flyby.config as config
from voyager_flyby.db import mark_stage_completed
from voyager_flyby.pipeline import Stage


class QCStage(Stage):
    @property
    def name(self) -> str:
        return "qc"

    @property
    def depends_on(self) -> List[str]:
        return ["ingest"]

    def run(self, conn) -> None:
        # Load hand-flagged bad images
        bad_list = []
        if os.path.exists(config.SATURN_BAD_IMAGES_JSON):
            with open(config.SATURN_BAD_IMAGES_JSON, "r") as f:
                bad_list = json.load(f)
        else:
            print(
                f"Warning: Bad images JSON not found at '{config.SATURN_BAD_IMAGES_JSON}'. Proceeding with empty list."
            )

        # Query all ingested image metadata
        rows = conn.execute("SELECT product_id, target_name FROM image_metadata").fetchall()
        if not rows:
            print("No image metadata found to QC. Run ingest first.")
            return

        print(f"Running QC on {len(rows)} records...")

        # Mutate in a single transaction
        conn.execute("BEGIN TRANSACTION;")
        try:
            for row in rows:
                product_id = row["product_id"]
                target_name = row["target_name"]

                is_hand_flagged_bad = 1 if product_id in bad_list else 0
                is_saturn_target = 1 if target_name == "SATURN" else 0
                is_used = 1 if (not is_hand_flagged_bad) and is_saturn_target else 0

                conn.execute(
                    """
                    UPDATE image_metadata
                    SET is_hand_flagged_bad = ?,
                        is_saturn_target = ?,
                        is_used = ?
                    WHERE product_id = ?
                    """,
                    (is_hand_flagged_bad, is_saturn_target, is_used, product_id),
                )
                mark_stage_completed(conn, "qc", product_id)
            conn.execute("COMMIT;")
        except Exception as e:
            conn.execute("ROLLBACK;")
            raise e

        print("QC complete.")
