import sqlite3
import pandas as pd
conn = sqlite3.connect("data/voyager_cache.___sqlite")
df = pd.read_sql_query("SELECT ring_pole_position_angle_deg, ring_pole_clock_angle_deg FROM image_geometry LIMIT 10", conn)
print(df)
