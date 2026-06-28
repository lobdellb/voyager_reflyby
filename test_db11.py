import sqlite3
import pandas as pd
import numpy as np
import pickle
import sys
sys.path.append('src')

from voyager_flyby.synthesis import fit_synthesis_3d_to_frame

conn = sqlite3.connect("data/cache/voyager_cache.sqlite")
df = pd.read_sql_query("SELECT a.img_member, a.saturn_center_x, a.saturn_center_y, a.saturn_radius, m.pickle_path, g.observer_ring_elevation_deg, g.phase_angle_deg FROM image_analysis a JOIN image_metadata m USING(img_member) LEFT JOIN images i ON i.file_path = m.img_member LEFT JOIN image_geometry g USING(image_id) WHERE g.phase_angle_deg > 140 LIMIT 1", conn)

print(df.iloc[0])
row = df.iloc[0]

with open('data/cache/' + row['pickle_path'], "rb") as f:
    arr = pickle.load(f)

prior_inc = np.pi/2 - np.radians(row['observer_ring_elevation_deg'])
fixed_ph = np.radians(row['phase_angle_deg'])

fit_res, history = fit_synthesis_3d_to_frame(
    arr, row['saturn_center_x'], row['saturn_center_y'], row['saturn_radius'],
    prior_inc=prior_inc,
    prior_roll=0.0,
    fixed_az=0.0,
    fixed_ph=fixed_ph,
    return_history=True,
    zncc_weight=0.5
)

print(fit_res)
