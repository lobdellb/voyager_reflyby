import pickle

import numpy as np
import pytest

from voyager_flyby import db
from voyager_flyby.stages.cog import CogStage, centroid_stats, compute_cog
from voyager_flyby.stages.ingest import SCHEMA as METADATA_SCHEMA
from voyager_flyby.stages.ingest import pickle_path


def test_centroid_single_delta():
    v = np.zeros((1000, 1000))
    v[123, 456] = 1.0
    r_c, c_c, spread, edge = centroid_stats(v)
    assert (r_c, c_c) == (123.0, 456.0)
    assert spread == 0.0
    assert edge == 123.0  # min(123, 456, 876, 543)


def test_centroid_uniform_box():
    v = np.zeros((1000, 1000))
    v[100:200, 300:500] = 1.0  # rows 100..199, cols 300..499
    r_c, c_c, spread, edge = centroid_stats(v)
    assert r_c == pytest.approx(149.5)
    assert c_c == pytest.approx(399.5)
    # discrete uniform variance: (n^2 - 1) / 12 per axis
    expected = np.sqrt((100**2 - 1) / 12 + (200**2 - 1) / 12)
    assert spread == pytest.approx(expected, rel=1e-6)
    assert edge == pytest.approx(149.5)


def test_centroid_off_center_gaussian():
    r, c = np.meshgrid(np.arange(1000), np.arange(1000), indexing="ij")
    sigma = 30.0
    v = np.exp(-((r - 700.0) ** 2 + (c - 250.0) ** 2) / (2 * sigma**2))
    r_c, c_c, spread, edge = centroid_stats(v)
    assert r_c == pytest.approx(700.0, abs=1e-6)
    assert c_c == pytest.approx(250.0, abs=1e-6)
    assert spread == pytest.approx(np.sqrt(2) * sigma, rel=1e-3)
    assert edge == pytest.approx(250.0, abs=1e-6)


def test_centroid_zero_mass_is_none():
    assert centroid_stats(np.zeros((1000, 1000))) is None


def test_compute_cog_bright_blob():
    # blob > 1% of the ROI so p99 lands inside it; zero background rescales to
    # exactly zero mass, so the centroid is analytically the blob center
    image = np.zeros((1000, 1000), dtype=np.float32)
    image[440:560, 640:760] = 5000.0
    r_c, c_c, spread, edge = compute_cog(image)
    assert r_c == pytest.approx(499.5)
    assert c_c == pytest.approx(699.5)
    assert edge == pytest.approx(min(r_c, c_c, 999 - r_c, 999 - c_c))


def test_compute_cog_flat_image_is_none():
    assert compute_cog(np.zeros((1000, 1000), dtype=np.float32)) is None
    assert compute_cog(np.full((1000, 1000), 7.0, dtype=np.float32)) is None


def _add_image(conn, images_dir, product_id, image=None, is_used=1):
    conn.execute(
        "INSERT INTO image_metadata (product_id, is_used) VALUES (?, ?)", (product_id, is_used)
    )
    if image is not None:
        with open(pickle_path(images_dir, product_id), "wb") as f:
            pickle.dump(image.astype(np.float32), f, protocol=5)


def test_stage_writes_rows_and_nulls(conn, images_dir):
    conn.execute(METADATA_SCHEMA)
    good = np.zeros((1000, 1000))
    good[100:250, 100:250] = 5000.0  # > 1% of the ROI, so p99 lands inside the blob
    _add_image(conn, images_dir, "GOOD0001_GEOMED", good)
    _add_image(conn, images_dir, "FLAT0001_GEOMED", np.zeros((1000, 1000)))
    _add_image(conn, images_dir, "LOST0001_GEOMED", image=None)  # pickle missing

    CogStage(images_dir=images_dir).run(conn)
    rows = {r["product_id"]: r for r in conn.execute("SELECT * FROM image_cog")}
    assert rows["GOOD0001_GEOMED"]["cog_row"] == pytest.approx(174.5)
    assert rows["FLAT0001_GEOMED"]["cog_row"] is None  # zero mass -> NULLs
    assert rows["LOST0001_GEOMED"]["cog_row"] is None  # failed load -> NULLs
    assert db.done_ids(conn, "cog") == set(rows)


def test_stage_resumes(conn, images_dir, capsys):
    conn.execute(METADATA_SCHEMA)
    _add_image(conn, images_dir, "FLAT0001_GEOMED", np.zeros((1000, 1000)))
    stage = CogStage(images_dir=images_dir)
    stage.run(conn)
    capsys.readouterr()
    stage.run(conn)
    assert "0 pending" in capsys.readouterr().out
