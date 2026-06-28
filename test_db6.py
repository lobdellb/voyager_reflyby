import sqlite3
import pandas as pd
pd.set_option('display.max_columns', None)
conn = sqlite3.connect("data/voyager_cache.___sqlite")
df = pd.read_sql_query("SELECT image_id, file_path, phase_angle_deg, ring_pole_position_angle_deg FROM images JOIN image_geometry USING(image_id) WHERE phase_angle_deg > 140 LIMIT 5", conn)
print(df)
