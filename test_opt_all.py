import sqlite3
import pandas as pd
import numpy as np
import pickle
import os
import sys

from voyager_flyby.synthesis import fit_synthesis_3d_to_frame

conn = sqlite3.connect("data/cache/voyager_cache.sqlite")
query = """
    SELECT m.img_member, m.pickle_path, a.saturn_center_x, a.saturn_center_y, 
           a.saturn_radius, a.spring_center_x, a.spring_center_y, a.cog_x, a.cog_y
    FROM image_metadata m
    LEFT JOIN image_analysis a USING (img_member)
    WHERE m.is_target = 1 AND m.pickle_path IS NOT NULL LIMIT 5
"""
df = pd.read_sql_query(query, conn)
conn.close()

for idx, row in df.iterrows():
    pkl_path = row['pickle_path']
    if not os.path.exists(pkl_path): continue
    print(f"Testing {row['img_member']}...")
    with open(pkl_path, "rb") as f:
        arr = pickle.load(f)
    
    prior_x = row.get("spring_center_x")
    if pd.isna(prior_x): prior_x = row.get("saturn_center_x")
    if pd.isna(prior_x): prior_x = row.get("cog_x")
    if pd.isna(prior_x): prior_x = 500.0
    
    prior_y = row.get("spring_center_y")
    if pd.isna(prior_y): prior_y = row.get("saturn_center_y")
    if pd.isna(prior_y): prior_y = row.get("cog_y")
    if pd.isna(prior_y): prior_y = 500.0
    
    prior_r = row.get("saturn_radius")
    if pd.isna(prior_r) or prior_r <= 0: prior_r = 100.0

    try:
        res = fit_synthesis_3d_to_frame(
            arr, prior_x, prior_y, prior_r,
            prior_inc=np.radians(15.0),
            prior_roll=0.0,
            fixed_az=0.0,
            fixed_ph=np.radians(30.0),
            return_history=True,
            zncc_weight=0.5
        )
        print("Success")
    except Exception as e:
        import traceback
        traceback.print_exc()
        sys.exit(1)
