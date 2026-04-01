import sqlite3
import json
from pathlib import Path

DB_PATH = Path("data/cache/voyager_cache.sqlite")
FILE_CACHE_DIR = Path("data/cache/images")

class PVLJSONEncoder(json.JSONEncoder):
    """Custom JSON encoder for PVL types if they are deeply nested."""
    def default(self, obj):
        try:
            return super().default(obj)
        except TypeError:
            # Fallback to string representation for pvl units/sets/etc
            return str(obj)

def init_cache():
    """Initializes the cache directories and SQLite schema."""
    FILE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    # The processed_images table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS processed_images (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            archive TEXT,
            lbl_member TEXT,
            img_member TEXT UNIQUE,
            pickle_path TEXT,
            is_target BOOLEAN,
            lbl_data JSON,
            target_name TEXT,
            instrument_name TEXT
        )
    ''')
    conn.commit()
    conn.close()

def get_db_connection():
    """Returns a connection to the SQLite cache formatted cleanly."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def is_metadata_processed(img_member: str) -> bool:
    """Check if the metadata (LBL) for an image has already been processed."""
    conn = get_db_connection()
    c = conn.cursor()
    c.execute('SELECT id FROM processed_images WHERE img_member = ?', (img_member,))
    row = c.fetchone()
    conn.close()
    return row is not None

def get_wanted_images(archive: str) -> list[str]:
    """Returns a list of img_member strings that need their IMG files extracted."""
    conn = get_db_connection()
    c = conn.cursor()
    c.execute('SELECT img_member FROM processed_images WHERE archive = ? AND is_target = 1 AND pickle_path IS NULL', (archive,))
    rows = c.fetchall()
    conn.close()
    return [r['img_member'] for r in rows]

def update_pickle_path(img_member: str, pickle_path: str):
    """Updates the database with the completed pickle path."""
    conn = get_db_connection()
    c = conn.cursor()
    c.execute('UPDATE processed_images SET pickle_path = ? WHERE img_member = ?', (pickle_path, img_member))
    conn.commit()
    conn.close()

def record_metadata(
    archive: str,
    lbl_member: str,
    img_member: str,
    is_target: bool,
    target_name: str = None,
    instrument_name: str = None,
    lbl_data: dict = None,
    flat_fields: dict = None
):
    """
    Store the processed LBL metadata in SQLite.
    We dynamically ensure columns exist for flat_fields before inserting.
    """
    conn = get_db_connection()
    cursor = conn.cursor()

    # 1. Dynamically add missing columns for flat fields
    if flat_fields:
        cursor.execute("PRAGMA table_info(processed_images)")
        existing_cols = {row['name'] for row in cursor.fetchall()}
        
        for k in flat_fields.keys():
            if k not in existing_cols:
                cursor.execute(f"ALTER TABLE processed_images ADD COLUMN \"{k}\" TEXT")
    
    # 2. Insert the row
    base_cols = ["archive", "lbl_member", "img_member", "is_target", "lbl_data", "target_name", "instrument_name"]
    vals = [archive, lbl_member, img_member, is_target, 
            json.dumps(lbl_data, cls=PVLJSONEncoder) if lbl_data else None,
            target_name, instrument_name]
    
    if flat_fields:
        cols = base_cols + [f"\"{k}\"" for k in flat_fields.keys()]
        vals = vals + [str(v) if v is not None else None for v in flat_fields.values()]
    else:
        cols = base_cols

    placeholders = ",".join(["?"] * len(cols))
    query = f"INSERT INTO processed_images ({','.join(cols)}) VALUES ({placeholders})"
    
    cursor.execute(query, tuple(vals))
    conn.commit()
    conn.close()
