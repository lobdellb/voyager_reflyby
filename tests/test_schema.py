import sqlite3
import pytest
from voyager_flyby.schema import sync_schema, PROCESSED_IMAGES_COLUMNS
from pathlib import Path

def test_sync_schema_initializes_empty_db(tmp_path: Path):
    db_path = tmp_path / "test_cache.sqlite"
    
    # Run sync schema on an empty database
    sync_schema(str(db_path))
    
    # Verify the database was created
    assert db_path.exists()
    
    # Inspect the schema
    conn = sqlite3.connect(db_path)
    c = conn.cursor()
    
    # Verify tables
    c.execute("SELECT name FROM sqlite_master WHERE type='table'")
    tables = {row[0] for row in c.fetchall()}
    assert "processed_images" in tables
    assert "image_histograms" in tables
    assert "quality_baseline" in tables
    
    # Verify processed_images columns were all loaded correctly
    c.execute("PRAGMA table_info(processed_images)")
    actual_columns = {row[1].lower() for row in c.fetchall()}
    expected_columns = {col.lower() for col in PROCESSED_IMAGES_COLUMNS.keys()}
    
    assert actual_columns == expected_columns, "The database schema did not initialize all expected columns."
    
    conn.close()

def test_sync_schema_is_idempotent(tmp_path: Path):
    db_path = tmp_path / "test_cache.sqlite"
    
    # First sync
    sync_schema(str(db_path))
    
    conn = sqlite3.connect(db_path)
    c = conn.cursor()
    c.execute("PRAGMA table_info(processed_images)")
    cols_1 = c.fetchall()
    conn.close()
    
    # Second sync
    sync_schema(str(db_path))
    
    conn = sqlite3.connect(db_path)
    c = conn.cursor()
    c.execute("PRAGMA table_info(processed_images)")
    cols_2 = c.fetchall()
    conn.close()
    
    assert len(cols_1) == len(cols_2), "Sync schema added unexpected columns on a subsequent run."
