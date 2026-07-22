import datetime
import json
import os
import pickle
from unittest.mock import patch

import numpy as np
import pytest

import voyager_flyby.config as config
from voyager_flyby.stages.cog import CoGStage
from voyager_flyby.stages.horizons import HorizonsStage
from voyager_flyby.stages.normalize import NormalizeStage
from voyager_flyby.stages.opus import OPUSStage
from voyager_flyby.stages.qc import QCStage


@pytest.fixture(autouse=True)
def patch_config(tmp_path, monkeypatch):
    """
    Isolates all files written or read by stages during tests to a temporary directory.
    """
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.sqlite"))
    monkeypatch.setattr(config, "IMAGES_DIR", str(tmp_path / "images"))
    monkeypatch.setattr(config, "EXTERNAL_DIR", str(tmp_path / "external"))
    monkeypatch.setattr(config, "SATURN_BAD_IMAGES_JSON", str(tmp_path / "saturn_bad_images.json"))
    os.makedirs(config.IMAGES_DIR, exist_ok=True)
    os.makedirs(config.EXTERNAL_DIR, exist_ok=True)


def test_qc_stage(db_conn):
    # Setup bad list JSON
    bad_pids = ["C1000_GEOMED"]
    with open(config.SATURN_BAD_IMAGES_JSON, "w") as f:
        json.dump(bad_pids, f)

    # Insert dummy records
    db_conn.execute(
        """
        INSERT INTO image_metadata (product_id, target_name, instrument_name, filter_name)
        VALUES
            ('C1000_GEOMED', 'SATURN', 'WA', 'CLEAR'),
            ('C2000_GEOMED', 'SATURN', 'NA', 'CLEAR'),
            ('C3000_GEOMED', 'TITAN', 'NA', 'CLEAR')
        """
    )

    stage = QCStage()
    stage.run(db_conn)

    # Verify results
    r1 = db_conn.execute("SELECT * FROM image_metadata WHERE product_id='C1000_GEOMED'").fetchone()
    assert r1["is_hand_flagged_bad"] == 1
    assert r1["is_saturn_target"] == 1
    assert r1["is_used"] == 0  # Hand flagged bad -> not used

    r2 = db_conn.execute("SELECT * FROM image_metadata WHERE product_id='C2000_GEOMED'").fetchone()
    assert r2["is_hand_flagged_bad"] == 0
    assert r2["is_saturn_target"] == 1
    assert r2["is_used"] == 1  # Valid Saturn -> used

    r3 = db_conn.execute("SELECT * FROM image_metadata WHERE product_id='C3000_GEOMED'").fetchone()
    assert r3["is_hand_flagged_bad"] == 0
    assert r3["is_saturn_target"] == 0  # Titan -> not Saturn
    assert r3["is_used"] == 0


def test_normalize_stage(db_conn):
    # Insert used image record
    pid = "C111_GEOMED"
    db_conn.execute("INSERT INTO image_metadata (product_id, is_used) VALUES (?, 1)", (pid,))

    # Create dummy image: background 10.0, target 90.0
    img = np.ones((1000, 1000), dtype=np.float32) * 10.0
    # Create a small 100x100 box inside the border of value 90.0
    img[100:200, 100:200] = 90.0

    # Save pickle
    with open(os.path.join(config.IMAGES_DIR, f"{pid}.pkl"), "wb") as f:
        pickle.dump(img, f)

    stage = NormalizeStage()
    stage.run(db_conn)

    res = db_conn.execute(
        "SELECT p01, p99 FROM histogram_norm WHERE product_id=?", (pid,)
    ).fetchone()
    assert res is not None
    # 1% percentile should be near 10, 99% near 90
    assert pytest.approx(res["p01"], abs=1) == 10.0
    assert pytest.approx(res["p99"], abs=1) == 90.0


def test_cog_stage(db_conn):
    pid = "C222_GEOMED"
    db_conn.execute("INSERT INTO image_metadata (product_id, is_used) VALUES (?, 1)", (pid,))

    # Create dummy image with a bright Gaussian/Box centered at row 400, col 600
    img = np.zeros((1000, 1000), dtype=np.float32)
    # Box shape of size 100x100
    # Center is at row 450, col 650 (slices: 400 to 500, 600 to 700)
    img[400:500, 600:700] = 50.0

    with open(os.path.join(config.IMAGES_DIR, f"{pid}.pkl"), "wb") as f:
        pickle.dump(img, f)

    stage = CoGStage()
    stage.run(db_conn)

    res = db_conn.execute("SELECT * FROM image_cog WHERE product_id=?", (pid,)).fetchone()
    assert res is not None
    # Centroid should be very close to row 449.5, col 649.5 (center of 400-499 and 600-699 indices)
    assert pytest.approx(res["cog_row"], abs=1.0) == 449.5
    assert pytest.approx(res["cog_col"], abs=1.0) == 649.5
    # Spread should be non-zero
    assert res["cog_spread_px"] > 0
    # Edge distance is distance to closest edge
    # cog_row is 449.5, cog_col is 649.5. Distance to edges:
    # Top: 449.5, Left: 649.5, Bottom: 550.5, Right: 350.5.
    # Min is 350.5
    assert pytest.approx(res["cog_edge_dist_px"], abs=1.0) == 350.5


@patch("requests.get")
def test_opus_stage(mock_get, db_conn):
    pid = "C333_GEOMED"
    db_conn.execute("INSERT INTO image_metadata (product_id, is_used) VALUES (?, 1)", (pid,))

    # Mock OPUS response
    mock_json = {
        "ring_geometry": {
            "phase1": 45.5,
            "sub_observer_planetographic_latitude1": 12.3,
            "sub_observer_iau_longitude1": 88.2,
            "ring_center_distance": 135000.0,
        }
    }
    mock_get.return_value.status_code = 200
    mock_get.return_value.json.return_value = mock_json
    mock_get.return_value.text = json.dumps(mock_json)

    stage = OPUSStage()
    stage.run(db_conn)

    res = db_conn.execute("SELECT * FROM opus_geometry WHERE product_id=?", (pid,)).fetchone()
    assert res is not None
    assert res["phase_angle_deg"] == 45.5
    assert res["sub_spacecraft_latitude_deg"] == 12.3
    assert res["sub_spacecraft_longitude_deg"] == 88.2
    assert res["ring_intercept_distance_km"] == 135000.0


@patch("requests.get")
def test_horizons_stage(mock_get, db_conn):
    # Insert metadata with min/max time
    t1 = datetime.datetime(1980, 11, 12, 18, 0, 0, tzinfo=datetime.timezone.utc)
    t2 = datetime.datetime(1980, 11, 12, 19, 0, 0, tzinfo=datetime.timezone.utc)

    db_conn.execute(
        """
        INSERT INTO image_metadata (product_id, image_time, is_used)
        VALUES ('C444_GEOMED', ?, 1), ('C555_GEOMED', ?, 1)
        """,
        (t1, t2),
    )

    # Mock Horizons response text
    horizons_text = """
    JPL/HORIZONS Vector Ephemeris
    $$SOE
    2444556.250000000 = A.D. 1980-Nov-12 18:00:00.0000 TDB
     X = 1.0E+05 Y = 2.0E+05 Z = 3.0E+05
     VX= 1.0E+01 VY= 2.0E+01 VZ= 3.0E+01
    2444556.291666667 = A.D. 1980-Nov-12 19:00:00.0000 TDB
     X = 1.1E+05 Y = 2.1E+05 Z = 3.1E+05
     VX= 1.1E+01 VY= 2.1E+01 VZ= 3.1E+01
    $$EOE
    """
    mock_get.return_value.status_code = 200
    mock_get.return_value.json.return_value = {"result": horizons_text}

    stage = HorizonsStage()
    stage.run(db_conn)

    res = db_conn.execute("SELECT COUNT(*) as c FROM horizons_state").fetchone()
    assert res["c"] == 2

    # Test Horizons interpolation helper
    from voyager_flyby.db import horizons_state_at

    # Interpolate half way between 18:00 and 19:00
    t_interp = datetime.datetime(1980, 11, 12, 18, 30, 0, tzinfo=datetime.timezone.utc)
    state, err = horizons_state_at(db_conn, t_interp)
    assert err is None
    assert state is not None
    assert state["x_km"] == 1.05e05
    assert state["vx_km_s"] == 10.5
