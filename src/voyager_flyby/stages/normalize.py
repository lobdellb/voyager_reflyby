import os
import pickle
from typing import List

import numpy as np

import voyager_flyby.config as config
from voyager_flyby.db import is_stage_completed, mark_stage_completed
from voyager_flyby.pipeline import Stage


class NormalizeStage(Stage):
    @property
    def name(self) -> str:
        return "normalize"

    @property
    def depends_on(self) -> List[str]:
        return ["ingest", "qc"]

    def run(self, conn) -> None:
        # Query all used images
        rows = conn.execute("SELECT product_id FROM image_metadata WHERE is_used = 1").fetchall()
        if not rows:
            print("No used images found. Run Ingest and QC first.")
            return

        print(f"Running normalization on {len(rows)} used products...")

        for row in rows:
            product_id = row["product_id"]

            # Skip if already completed
            if is_stage_completed(conn, "normalize", product_id):
                continue

            pickle_path = os.path.join(config.IMAGES_DIR, f"{product_id}.pkl")
            if not os.path.exists(pickle_path):
                raise FileNotFoundError(
                    f"Pickle file missing for ingested used product: {pickle_path}"
                )

            # Load image
            with open(pickle_path, "rb") as f:
                image = pickle.load(f)

            # Mask out border margin
            margin = config.NORMALIZE_BORDER_MARGIN_PX
            roi = image[margin:-margin, margin:-margin]

            # Compute percentiles
            p01, p99 = np.percentile(roi, config.NORMALIZE_PERCENTILES)

            # Upsert in transaction
            conn.execute("BEGIN TRANSACTION;")
            try:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO histogram_norm (product_id, p01, p99)
                    VALUES (?, ?, ?)
                    """,
                    (product_id, float(p01), float(p99)),
                )
                mark_stage_completed(conn, "normalize", product_id)
                conn.execute("COMMIT;")
            except Exception as e:
                conn.execute("ROLLBACK;")
                raise e

        print("Normalization complete.")
