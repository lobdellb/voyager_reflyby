import sqlite3
import pandas as pd
conn = sqlite3.connect("data/voyager_cache.___sqlite")
df = pd.read_sql_query("SELECT file_path FROM images WHERE file_path LIKE '%3480725%'", conn)
print(df)
