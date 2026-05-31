import pytest
import sqlite3
import json
from voyager_flyby import cache, filters
from voyager_flyby.cache import PVLJSONEncoder

class DummyObj:
    def __init__(self, val):
        self.val = val
    def __str__(self):
        return f"Dummy({self.val})"

def test_pvl_json_encoder():
    encoder = PVLJSONEncoder()
    # Test built-in types
    assert encoder.encode({"a": 1, "b": "str", "c": [1,2,3]}) == '{"a": 1, "b": "str", "c": [1, 2, 3]}'
    # Test fall-back for custom objects
    obj = DummyObj("test")
    encoded = encoder.encode({"obj": obj})
    assert encoded == '{"obj": "Dummy(test)"}'

def test_init_cache(mock_cache_paths):
    cache.init_cache()
    assert cache.FILE_CACHE_DIR.exists()
    assert cache.DB_PATH.exists()
    
    conn = cache.get_db_connection()
    c = conn.cursor()
    c.execute("PRAGMA table_info(image_metadata)")
    cols = {row['name'] for row in c.fetchall()}
    assert {"id", "archive", "lbl_member", "img_member", "pickle_path", "is_target", "lbl_data", "target_name", "instrument_name"}.issubset(cols)
    conn.close()

def test_record_metadata(init_db):
    flat = {"TARGET_NAME": "SATURN", "INSTRUMENT_NAME": "IMAGING SCIENCE SUBSYSTEM", "START_TIME": "1980-11-01", "CUSTOM_FIELD": "VALUE"}
    lbl_data = {"key": "val"}
    
    cache.record_metadata(
        archive="test.tar.gz",
        lbl_member="test.lbl",
        img_member="test.img",
        is_target=True,
        target_name="TEST_TAR",
        instrument_name="WIDE ANGLE CAMERA",
        lbl_data=lbl_data,
        flat_fields=flat
    )
    
    conn = cache.get_db_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM image_metadata")
    row = c.fetchone()
    conn.close()
    
    assert row['archive'] == "test.tar.gz"
    assert row['start_time'] == "1980-11-01" # Matches explicitly defined schema mapping

def test_is_metadata_processed(init_db):
    assert not cache.is_metadata_processed("nonexistent.img")
    
    cache.record_metadata(
        archive="test.tar.gz",
        lbl_member="test.lbl",
        img_member="test.img",
        is_target=True
    )
    assert cache.is_metadata_processed("test.img")

def test_get_images_wanted(init_db):
    # Setup: 1 target without pickle, 1 target with pickle, 1 non-target
    cache.record_metadata("test.tar.gz", "t1.lbl", "t1.img", is_target=True, instrument_name="WIDE ANGLE", flat_fields={"START_TIME": "1980-11-01"})
    cache.record_metadata("test.tar.gz", "t2.lbl", "t2.img", is_target=True, instrument_name="WIDE ANGLE", flat_fields={"START_TIME": "1980-11-01"})
    cache.update_pickle_path("t2.img", "/path/to/pickle.pkl")
    cache.record_metadata("test.tar.gz", "nt1.lbl", "nt1.img", is_target=False, instrument_name="WIDE ANGLE", flat_fields={"START_TIME": "1980-11-01"})
    
    wanted = [r['img_member'] for r in cache.get_images(filters.FILTER_WANTED_IMAGES, params=("test.tar.gz",), select="m.img_member")]
    assert wanted == ["t1.img"]

def test_get_image_metadata_count(init_db):
    assert cache.get_processed_images_count() == 0
    cache.record_metadata("test.tar.gz", "t1.lbl", "t1.img", is_target=True)
    assert cache.get_processed_images_count() == 1

def test_get_unique_archives(init_db):
    cache.record_metadata("t1.tar.gz", "1.lbl", "1.img", is_target=True)
    cache.record_metadata("t1.tar.gz", "2.lbl", "2.img", is_target=True)
    cache.record_metadata("t2.tar.gz", "3.lbl", "3.img", is_target=True)
    assert cache.get_unique_archives() == {"t1.tar.gz", "t2.tar.gz"}

def test_has_missing_pickles(init_db):
    cache.record_metadata("test.tar.gz", "t1.lbl", "t1.img", is_target=True, instrument_name="WIDE ANGLE", flat_fields={"START_TIME": "1980-11-01"})
    assert any(cache.get_images(filters.FILTER_MISSING_PICKLES, select="1")) is True
    cache.update_pickle_path("t1.img", "done")
    assert any(cache.get_images(filters.FILTER_MISSING_PICKLES, select="1")) is False

def test_get_images_ordered_target(init_db):
    cache.record_metadata("test.tar.gz", "t1.lbl", "t1.img", is_target=True, instrument_name="WIDE ANGLE", flat_fields={"START_TIME": "1980-11-02"})
    cache.record_metadata("test.tar.gz", "t2.lbl", "t2.img", is_target=True, instrument_name="WIDE ANGLE", flat_fields={"START_TIME": "1980-11-01"})
    
    rows = cache.get_images(filters.FILTER_ORDERED_TARGET_IMAGES, order_by="ORDER BY m.START_TIME ASC")
    assert len(rows) == 2
    assert rows[0]['img_member'] == 't2.img'
    assert rows[1]['img_member'] == 't1.img'

def test_update_image_analysis_fields(init_db):
    cache.record_metadata("test.tar.gz", "t1.lbl", "t1.img", is_target=True)
    cache.update_image_analysis_fields("t1.img", saturn_center_x=10.0, saturn_center_y=20.0, saturn_radius=5.0)
    
    conn = cache.get_db_connection()
    c = conn.cursor()
    c.execute("SELECT saturn_center_x, saturn_center_y, saturn_radius FROM image_analysis WHERE img_member='t1.img'")
    row = c.fetchone()
    conn.close()
    
    assert row['saturn_center_x'] == 10.0
    assert row['saturn_center_y'] == 20.0
    assert row['saturn_radius'] == 5.0

def test_get_images_unprocessed_centering(init_db):
    cache.record_metadata("test.tar.gz", "t1.lbl", "t1.img", is_target=True)
    cache.record_metadata("test.tar.gz", "t2.lbl", "t2.img", is_target=True)
    cache.update_pickle_path("t1.img", "done")
    cache.update_pickle_path("t2.img", "done")

    cache.update_image_analysis_fields("t1.img", saturn_center_x=1.0, saturn_center_y=1.0, saturn_radius=1.0)

    unprocessed = cache.get_images(filters.FILTER_UNPROCESSED_CENTERING)
    assert len(unprocessed) == 1
    assert unprocessed[0]['img_member'] == "t2.img"


def _insert_valid_target(img_member="t1.img"):
    """Insert a target image that passes VALID_IMAGE_WITH_PICKLE_SQL (wide-angle in the flyby window)."""
    cache.record_metadata(
        "test.tar.gz", f"{img_member}.lbl", img_member,
        is_target=True,
        instrument_name="IMAGING SCIENCE SUBSYSTEM - WIDE ANGLE CAMERA",
        flat_fields={"START_TIME": "1980-11-01"},
    )
    cache.update_pickle_path(img_member, "/fake/path.pkl")
    cache.update_image_analysis_fields(
        img_member,
        revised_saturn_center_x=100.0,
        revised_saturn_center_y=100.0,
        revised_saturn_radius=50.0,
        dirty_histograms=1,
    )


def test_insert_image_histograms_is_idempotent(init_db):
    """Calling insert_image_histograms twice must leave exactly 2 rows, not 4."""
    _insert_valid_target()
    hist = [0] * 256
    cache.insert_image_histograms("t1.img", hist, hist, True)
    cache.insert_image_histograms("t1.img", hist, hist, True)

    conn = cache.get_db_connection()
    count = conn.execute(
        "SELECT COUNT(*) FROM image_histograms WHERE img_member = 't1.img'"
    ).fetchone()[0]
    conn.close()

    assert count == 2, f"Expected 2 histogram rows after two inserts, got {count}"


def test_histogram_filter_no_row_multiplication(init_db):
    """FILTER_UNPROCESSED_HISTOGRAMS must return exactly one row per image
    even when stale histogram records exist from previous runs."""
    _insert_valid_target()

    # Simulate two previous buggy runs — 4 stale histogram rows
    conn = cache.get_db_connection()
    for _ in range(2):
        conn.execute(
            "INSERT INTO image_histograms (img_member, region, histogram, is_saturn_detected) VALUES (?, ?, ?, ?)",
            ("t1.img", "saturn", "[]", 1),
        )
        conn.execute(
            "INSERT INTO image_histograms (img_member, region, histogram, is_saturn_detected) VALUES (?, ?, ?, ?)",
            ("t1.img", "not_saturn", "[]", 1),
        )
    conn.commit()
    conn.close()

    rows = cache.get_images(filters.FILTER_UNPROCESSED_HISTOGRAMS)
    matched = [r for r in rows if r["img_member"] == "t1.img"]

    assert len(matched) == 1, f"Expected 1 row for t1.img, got {len(matched)} (row multiplication bug)"
