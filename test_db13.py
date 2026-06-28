import sqlite3
import pandas as pd
conn = sqlite3.connect("data/cache/voyager_cache.sqlite")
print(pd.read_sql_query("SELECT m.image_id as m_image_id, i.image_id as i_image_id, i.product_id FROM image_metadata m JOIN images i ON i.file_path LIKE '%' || m.img_member || '%' LIMIT 1", conn))
