import os
import pickle
from typing import List

import numpy as np

import voyager_flyby.config as config
from voyager_flyby.db import is_stage_completed, mark_stage_completed
from voyager_flyby.pipeline import Stage


class CoGStage(Stage):
    @property
    def name(self) -> str:
        return "cog"

    @property
    def depends_on(self) -> List[str]:
        return ["ingest", "qc"]

    def run(self, conn) -> None:
        # Query all used images
        rows = conn.execute("SELECT product_id FROM image_metadata WHERE is_used = 1").fetchall()
        if not rows:
            print("No used images found. Run Ingest and QC first.")
            return

        print(f"Running CoG calculation on {len(rows)} used products...")

        # Pre-create index grids for 1000x1000 image shape
        # row_indices[i, j] = i, col_indices[i, j] = j
        row_indices, col_indices = np.indices(
            (config.EXPORT_SOURCE_SIZE, config.EXPORT_SOURCE_SIZE)
        )

        for row_data in rows:
            product_id = row_data["product_id"]

            if is_stage_completed(conn, "cog", product_id):
                continue

            pickle_path = os.path.join(config.IMAGES_DIR, f"{product_id}.pkl")
            if not os.path.exists(pickle_path):
                raise FileNotFoundError(
                    f"Pickle file missing for ingested used product: {pickle_path}"
                )

            with open(pickle_path, "rb") as f:
                image = pickle.load(f)

            # Compute local ROI percentiles
            margin = config.NORMALIZE_BORDER_MARGIN_PX
            roi = image[margin:-margin, margin:-margin]
            p01, p99 = np.percentile(roi, config.NORMALIZE_PERCENTILES)

            # Local normalization over the full frame
            denom = p99 - p01
            if denom == 0:
                v = np.zeros_like(image)
            else:
                v = np.clip((image - p01) / denom, 0.0, 1.0)

            M = v.sum()

            if M == 0:
                # Insert NULLs if the image is entirely dark / failed to load
                cog_row = None
                cog_col = None
                cog_spread = None
                cog_edge_dist = None
            else:
                # Intensity-weighted centroid
                cog_row = float((v * row_indices).sum() / M)
                cog_col = float((v * col_indices).sum() / M)

                # Weighted RMS spread (radius)
                # spread_px = sqrt( sum( v_i * ((r_i - r_c)^2 + (c_i - c_c)^2) ) / M )
                dist_sq = (row_indices - cog_row) ** 2 + (col_indices - cog_col) ** 2
                cog_spread = float(np.sqrt((dist_sq * v).sum() / M))

                # Edge distance
                # Max index is 999 since shape is 1000x1000
                cog_edge_dist = float(
                    min(
                        cog_row,
                        cog_col,
                        (config.EXPORT_SOURCE_SIZE - 1) - cog_row,
                        (config.EXPORT_SOURCE_SIZE - 1) - cog_col,
                    )
                )

            # Upsert into DB
            conn.execute("BEGIN TRANSACTION;")
            try:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO image_cog (
                        product_id, cog_row, cog_col, cog_spread_px, cog_edge_dist_px
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (product_id, cog_row, cog_col, cog_spread, cog_edge_dist),
                )
                mark_stage_completed(conn, "cog", product_id)
                conn.execute("COMMIT;")
            except Exception as e:
                conn.execute("ROLLBACK;")
                raise e

        print("CoG stage complete.")
