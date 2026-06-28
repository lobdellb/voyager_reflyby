import sqlite3
import pandas as pd
conn = sqlite3.connect("data/voyager_cache.___sqlite")
df = pd.read_sql_query("SELECT * FROM images JOIN image_geometry USING(image_id) LIMIT 1", conn)
print(df.columns)
