import sqlite3
import pandas as pd
conn = sqlite3.connect("data/cache/voyager_cache.sqlite")
print(pd.read_sql_query("SELECT * FROM image_metadata LIMIT 1", conn).columns)
