import sqlite3
import pandas as pd
conn = sqlite3.connect("data/cache/voyager_cache.sqlite")
print(pd.read_sql_query("SELECT img_member FROM image_metadata LIMIT 5", conn))
