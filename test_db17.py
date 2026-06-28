import sqlite3
import pandas as pd
conn = sqlite3.connect("data/cache/voyager_cache.sqlite")
print("images:", pd.read_sql_query("SELECT count(*) FROM images", conn).iloc[0,0])
print("image_geometry:", pd.read_sql_query("SELECT count(*) FROM image_geometry", conn).iloc[0,0])
