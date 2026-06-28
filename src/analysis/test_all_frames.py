import sqlite3
import pandas as pd
import numpy as np
import pickle
import os
from pathlib import Path
from voyager_flyby.synthesis import fit_synthesis_to_frame, render_saturn_model, evaluate_synthesis_fit, get_gradients

_root = Path(__file__).resolve().parent.parent.parent
db_path = _root / "data/cache/voyager_cache.sqlite"

if __name__ == "__main__":
    if not db_path.exists():
        print(f"Database not found at {db_path}.")
        exit(1)

    conn = sqlite3.connect(str(db_path))
    query = """
        SELECT 
            m.img_member,
            m.start_time,
            m.exposure_duration,
            m.filter_name,
            m.instrument_name,
            m.image_lines,
            m.image_line_samples,
            m.pickle_path,
            a.saturn_center_x,
            a.saturn_center_y,
            a.saturn_radius,
            a.spring_center_x,
            a.spring_center_y,
            a.cog_x,
            a.cog_y
        FROM image_metadata m
        LEFT JOIN image_analysis a USING (img_member)
        WHERE m.is_target = 1
          AND (
            (m.start_time >= '1980-10-20' AND m.start_time < '1980-12-01' AND m.instrument_name LIKE '%WIDE ANGLE%')
            OR
            ((m.start_time < '1980-10-20' OR m.start_time >= '1980-12-01') AND m.instrument_name NOT LIKE '%WIDE ANGLE%')
          )
    """
    df = pd.read_sql_query(query, conn)
    conn.close()

    print(f"Total frames: {len(df)}")

    for idx, row in df.iterrows():
        pkl_path = row['pickle_path']
        if not pkl_path or not os.path.exists(pkl_path):
            print(f"Frame {idx}: pickle not found at {pkl_path}")
            continue
            
        try:
            with open(pkl_path, "rb") as f:
                arr = pickle.load(f)
                
            prior_x = row.get("spring_center_x")
            if prior_x is None or prior_x < 0 or np.isnan(prior_x):
                prior_x = row.get("saturn_center_x")
                if prior_x is None or prior_x < 0 or np.isnan(prior_x):
                    prior_x = row.get("cog_x")
                    if prior_x is None or prior_x < 0 or np.isnan(prior_x):
                        prior_x = 500.0
            prior_y = row.get("spring_center_y")
            if prior_y is None or prior_y < 0 or np.isnan(prior_y):
                prior_y = row.get("saturn_center_y")
                if prior_y is None or prior_y < 0 or np.isnan(prior_y):
                    prior_y = row.get("cog_y")
                    if prior_y is None or prior_y < 0 or np.isnan(prior_y):
                        prior_y = 500.0
            prior_r = row.get("saturn_radius")
            if prior_r is None or prior_r <= 0 or np.isnan(prior_r):
                prior_r = 100.0
                
            # Run fit_synthesis_to_frame
            fit_res, history = fit_synthesis_to_frame(
                arr, prior_x, prior_y, prior_r,
                fixed_angles=None,
                return_history=True
            )
            print(f"Frame {idx}: successfully fit.")
        except Exception as e:
            print(f"ERROR on Frame {idx}: {e}")
            import traceback
            traceback.print_exc()
            break
