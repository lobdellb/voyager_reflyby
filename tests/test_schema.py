import sqlite3
import pytest
from voyager_flyby.schema import sync_schema, IMAGE_METADATA_COLUMNS, IMAGE_ANALYSIS_COLUMNS
from pathlib import Path


def test_sync_schema_initializes_empty_db(tmp_path: Path):
    db_path = tmp_path / "test_cache.sqlite"
    sync_schema(str(db_path))

    assert db_path.exists()

    conn = sqlite3.connect(db_path)
    c = conn.cursor()

    c.execute("SELECT name FROM sqlite_master WHERE type='table'")
    tables = {row[0] for row in c.fetchall()}
    assert "image_metadata" in tables
    assert "image_analysis" in tables
    assert "image_histograms" not in tables
    assert "quality_baseline" not in tables

    c.execute("PRAGMA table_info(image_metadata)")
    actual_columns = {row[1].lower() for row in c.fetchall()}
    expected_columns = {col.lower() for col in IMAGE_METADATA_COLUMNS.keys()}
    assert actual_columns == expected_columns

    conn.close()


def test_sync_schema_is_idempotent(tmp_path: Path):
    db_path = tmp_path / "test_cache.sqlite"

    sync_schema(str(db_path))
    conn = sqlite3.connect(db_path)
    cols_1 = conn.execute("PRAGMA table_info(image_metadata)").fetchall()
    conn.close()

    sync_schema(str(db_path))
    conn = sqlite3.connect(db_path)
    cols_2 = conn.execute("PRAGMA table_info(image_metadata)").fetchall()
    conn.close()

    assert len(cols_1) == len(cols_2)


def test_sync_schema_drops_obsolete_tables(tmp_path: Path):
    db_path = tmp_path / "test_cache.sqlite"
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE image_histograms (id INTEGER PRIMARY KEY, junk TEXT)")
    conn.execute("CREATE TABLE quality_baseline (id INTEGER PRIMARY KEY, data TEXT)")
    conn.commit()
    conn.close()

    sync_schema(str(db_path))

    conn = sqlite3.connect(db_path)
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    conn.close()

    assert "image_histograms" not in tables
    assert "quality_baseline" not in tables


def test_sync_schema_removes_stale_columns(tmp_path: Path):
    db_path = tmp_path / "test_cache.sqlite"

    # Simulate an old-style image_analysis with extra columns
    conn = sqlite3.connect(db_path)
    conn.execute("""
        CREATE TABLE image_analysis (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            img_member TEXT UNIQUE,
            saturn_center_x REAL,
            temporal_center_x REAL,
            norm_black_point REAL,
            revised_saturn_center_x REAL
        )
    """)
    conn.execute("INSERT INTO image_analysis (img_member, saturn_center_x) VALUES ('test.img', 42.0)")
    conn.commit()
    conn.close()

    sync_schema(str(db_path))

    conn = sqlite3.connect(db_path)
    cols = {row[1].lower() for row in conn.execute("PRAGMA table_info(image_analysis)").fetchall()}
    desired = {col.lower() for col in IMAGE_ANALYSIS_COLUMNS}

    assert cols == desired
    assert "temporal_center_x" not in cols
    assert "norm_black_point" not in cols
    assert "revised_saturn_center_x" not in cols

    # Data we care about survived
    row = conn.execute("SELECT saturn_center_x FROM image_analysis WHERE img_member='test.img'").fetchone()
    assert row[0] == 42.0
    conn.close()
