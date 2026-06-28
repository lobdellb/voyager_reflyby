import sqlite3
import pandas as pd
conn = sqlite3.connect("data/voyager_cache.___sqlite")
df = pd.read_sql_query("SELECT * FROM images LIMIT 5", conn)
print(df.columns)
print(df[['image_id', 'opus_id', 'file_path']].head())
