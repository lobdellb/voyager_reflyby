import sqlite3
import pandas as pd
conn = sqlite3.connect("data/voyager_cache.___sqlite")
df = pd.read_sql_query("SELECT observer_ring_elevation_deg, ring_pole_position_angle_deg, phase_angle_deg FROM image_geometry LIMIT 5", conn)
print(df)
