import pickle
from datetime import UTC, datetime

import numpy as np

from voyager_flyby import db
from voyager_flyby.stages.ingest import IngestStage, pickle_path

ACCEPTED = {"CTEST001_GEOMED", "CTEST002_GEOMED", "CTEST003_GEOMED"}


def _run(conn, source_dir, images_dir):
    stage = IngestStage(source_dir=source_dir, images_dir=images_dir)
    stage.run(conn)
    return stage


def test_ingest_accepts_only_iss_geomed_data_products(conn, source_dir, images_dir):
    _run(conn, source_dir, images_dir)
    rows = conn.execute("SELECT * FROM image_metadata ORDER BY product_id").fetchall()
    assert {r["product_id"] for r in rows} == ACCEPTED
    # CTEST004 is CALIB (not GEOMED); CTEST005 is non-ISS; the BROWSE decoy is not DATA/


def test_ingest_populates_metadata_columns(conn, source_dir, images_dir):
    _run(conn, source_dir, images_dir)
    row = conn.execute(
        "SELECT * FROM image_metadata WHERE product_id = 'CTEST001_GEOMED'"
    ).fetchone()
    assert row["instrument_name"] == "IMAGING SCIENCE SUBSYSTEM - NARROW ANGLE"
    assert row["target_name"] == "SATURN"
    assert row["filter_name"] == "CLEAR"
    assert row["image_time"] == datetime(1980, 10, 1, tzinfo=UTC)
    assert row["exposure_duration"] == 0.36
    assert row["scan_mode_id"] == "3:1"
    assert row["gain_mode_id"] == "LOW"
    assert row["edit_mode_id"] == "1:1"
    assert row["source_archive"] == "VGISS_MINI.tar.gz"
    assert '"PRODUCT_ID"' in row["pvl_json"]
    # QC columns untouched by ingest
    assert row["is_hand_flagged_bad"] is None
    assert row["is_saturn_target"] is None
    assert row["is_used"] is None
    # the BROWSE decoy for CTEST001 says TARGET_NAME = "DECOY"; DATA won
    assert row["target_name"] != "DECOY"


def test_ingest_rejects_undersized_image(conn, source_dir, images_dir, capsys):
    # CTEST006's label claims 1000x1000 but its VICAR data is 800x800 (a real
    # dataset quirk): rejected in Pass 2, metadata row dropped, archive still completes
    _run(conn, source_dir, images_dir)
    out = capsys.readouterr().out
    assert "rejecting product" in out and "CTEST006_GEOMED" in out
    row = conn.execute(
        "SELECT COUNT(*) FROM image_metadata WHERE product_id = 'CTEST006_GEOMED'"
    ).fetchone()
    assert row[0] == 0
    assert not pickle_path(images_dir, "CTEST006_GEOMED").exists()
    _run(conn, source_dir, images_dir)
    assert "complete, skipping" in capsys.readouterr().out


def test_ingest_unk_time_becomes_null(conn, source_dir, images_dir):
    _run(conn, source_dir, images_dir)
    row = conn.execute(
        "SELECT image_time FROM image_metadata WHERE product_id = 'CTEST002_GEOMED'"
    ).fetchone()
    assert row["image_time"] is None


def test_ingest_writes_pickles_and_state(conn, source_dir, images_dir):
    _run(conn, source_dir, images_dir)
    assert db.done_ids(conn, "ingest") == ACCEPTED
    for pid in ACCEPTED:
        with open(pickle_path(images_dir, pid), "rb") as f:
            image = pickle.load(f)
        assert image.shape == (1000, 1000)
        assert image.dtype == np.float32
    with open(pickle_path(images_dir, "CTEST001_GEOMED"), "rb") as f:
        image = pickle.load(f)
    assert image[0, 0] == 100.0
    assert image[500, 400] == 1100.0  # the off-center bright block


def test_ingest_second_run_skips_archive(conn, source_dir, images_dir, capsys):
    _run(conn, source_dir, images_dir)
    mtimes = {pid: pickle_path(images_dir, pid).stat().st_mtime_ns for pid in ACCEPTED}
    capsys.readouterr()
    _run(conn, source_dir, images_dir)
    assert "complete, skipping" in capsys.readouterr().out
    assert {pid: pickle_path(images_dir, pid).stat().st_mtime_ns for pid in ACCEPTED} == mtimes


def test_missing_pickle_overrides_done(conn, source_dir, images_dir):
    _run(conn, source_dir, images_dir)
    pickle_path(images_dir, "CTEST001_GEOMED").unlink()
    _run(conn, source_dir, images_dir)
    assert pickle_path(images_dir, "CTEST001_GEOMED").exists()


def test_mark_dirty_one_product_redoes_only_it(conn, source_dir, images_dir):
    from voyager_flyby import pipeline

    _run(conn, source_dir, images_dir)
    mtimes = {pid: pickle_path(images_dir, pid).stat().st_mtime_ns for pid in ACCEPTED}
    db.clear_state(conn, "ingest", "CTEST002_GEOMED")
    del pipeline  # mark-dirty is exercised via clear_state; graph walk tested in test_pipeline
    _run(conn, source_dir, images_dir)
    after = {pid: pickle_path(images_dir, pid).stat().st_mtime_ns for pid in ACCEPTED}
    assert after["CTEST002_GEOMED"] > mtimes["CTEST002_GEOMED"]
    assert after["CTEST001_GEOMED"] == mtimes["CTEST001_GEOMED"]
    assert after["CTEST003_GEOMED"] == mtimes["CTEST003_GEOMED"]
