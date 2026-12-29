import pickle

import numpy as np
import pytest

from voyager_flyby import db
from voyager_flyby.stages.ingest import SCHEMA as METADATA_SCHEMA
from voyager_flyby.stages.ingest import pickle_path
from voyager_flyby.stages.normalize import NormalizeStage, border_roi


def _add_image(conn, images_dir, product_id, image, is_used=1):
    conn.execute(
        "INSERT INTO image_metadata (product_id, is_used) VALUES (?, ?)", (product_id, is_used)
    )
    with open(pickle_path(images_dir, product_id), "wb") as f:
        pickle.dump(image.astype(np.float32), f, protocol=5)


@pytest.fixture
def prepared(conn):
    conn.execute(METADATA_SCHEMA)
    return conn


def test_border_roi_shape():
    image = np.zeros((1000, 1000))
    assert border_roi(image, 20).shape == (960, 960)


def test_known_percentiles(prepared, images_dir):
    # interior constant 5.0 -> p01 = p99 = 5; a hot border must not leak in
    image = np.full((1000, 1000), 5.0)
    image[0, :] = 60000.0
    image[:, -1] = 60000.0
    _add_image(prepared, images_dir, "P1_GEOMED", image)
    NormalizeStage(images_dir=images_dir).run(prepared)
    row = prepared.execute("SELECT * FROM histogram_norm").fetchone()
    assert row["p01"] == 5.0
    assert row["p99"] == 5.0


def test_percentiles_match_numpy_on_gradient(prepared, images_dir):
    rng = np.random.default_rng(42)
    image = rng.uniform(0, 1000, size=(1000, 1000))
    _add_image(prepared, images_dir, "P1_GEOMED", image)
    NormalizeStage(images_dir=images_dir).run(prepared)
    row = prepared.execute("SELECT * FROM histogram_norm").fetchone()
    expected = np.percentile(image.astype(np.float32)[20:-20, 20:-20], (1.0, 99.0))
    assert row["p01"] == pytest.approx(expected[0])
    assert row["p99"] == pytest.approx(expected[1])


def test_only_used_images_are_processed(prepared, images_dir):
    _add_image(prepared, images_dir, "USED0001_GEOMED", np.ones((1000, 1000)))
    _add_image(prepared, images_dir, "SKIP0001_GEOMED", np.ones((1000, 1000)), is_used=0)
    NormalizeStage(images_dir=images_dir).run(prepared)
    pids = [r["product_id"] for r in prepared.execute("SELECT product_id FROM histogram_norm")]
    assert pids == ["USED0001_GEOMED"]
    assert db.done_ids(prepared, "normalize") == {"USED0001_GEOMED"}


def test_resume_skips_done(prepared, images_dir, capsys):
    _add_image(prepared, images_dir, "P1_GEOMED", np.ones((1000, 1000)))
    stage = NormalizeStage(images_dir=images_dir)
    stage.run(prepared)
    capsys.readouterr()
    stage.run(prepared)
    assert "0 pending" in capsys.readouterr().out
