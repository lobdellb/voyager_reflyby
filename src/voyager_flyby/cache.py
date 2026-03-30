import sqlite3
from pathlib import Path

DB_PATH = Path("data/cache/voyager_cache.sqlite")
FILE_CACHE_DIR = Path("data/cache/images")

def init_cache():
    """Initializes the cache directories and SQLite schema."""
    FILE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    # Store metadata that is appropriate for SQLite
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS image_metadata (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            filename TEXT UNIQUE,
            saturn_center_x REAL,
            saturn_center_y REAL
        )
    ''')
    conn.commit()
    conn.close()

def get_db_connection():
    """Returns a connection to the SQLite cache."""
    return sqlite3.connect(DB_PATH)
