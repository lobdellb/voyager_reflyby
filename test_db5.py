import sqlite3
import pandas as pd
conn = sqlite3.connect("data/voyager_cache.___sqlite")
df = pd.read_sql_query("SELECT image_id, opus_id, file_path FROM images WHERE file_path LIKE '%3480725%'", conn)
img_id = df.iloc[0]['image_id']
geom = pd.read_sql_query(f"SELECT observer_ring_elevation_deg, ring_pole_position_angle_deg, phase_angle_deg, incidence_angle_deg, emission_angle_deg, solar_ring_elevation_deg FROM image_geometry WHERE image_id = {img_id}", conn)
print("Image ID:", img_id)
print("Geometry:")
print(geom.T)
