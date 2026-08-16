from __future__ import annotations

import pickle
from datetime import UTC, datetime

import numpy as np
import pytest

from voyager_flyby import config, db, pipeline
from voyager_flyby.stages import cog, ingest, normalize


def _add_used_metadata(connection, product_id):
    connection.execute(
        """
        INSERT INTO image_metadata(
            product_id, target_name, instrument_name, image_time, pvl_json,
            image_lines, image_line_samples, is_used
        )
        VALUES (?, 'SATURN', ?, ?, '{}', ?, ?, 1)
        """,
        (
            product_id,
            config.INSTRUMENT_NA,
            datetime(1980, 11, 1, tzinfo=UTC),
            config.INGEST_EXPECTED_SHAPE[0],
            config.INGEST_EXPECTED_SHAPE[1],
        ),
    )
    connection.commit()


@pytest.fixture
def small_geometry(monkeypatch):
    monkeypatch.setattr(config, "INGEST_EXPECTED_SHAPE", (10, 10))
    monkeypatch.setattr(config, "NORMALIZE_BORDER_MARGIN_PX", 1)


def test_thresholds_use_inner_roi(small_geometry):
    image = np.arange(100, dtype=np.float32).reshape(10, 10)
    image[[0, -1], :] = 10_000
    image[:, [0, -1]] = 10_000
    expected = np.percentile(image[1:9, 1:9], (1, 99))
    assert normalize.thresholds(image) == pytest.approx(expected)


def test_rescale_handles_flat_range():
    image = np.full((3, 3), 7, dtype=np.float32)
    actual = normalize.apply_rescale(image, 7, 7)
    np.testing.assert_array_equal(actual, np.zeros_like(image))


def test_normalize_stage_is_resumable(tmp_path, small_geometry):
    database = tmp_path / "cache.sqlite"
    images = tmp_path / "images"
    images.mkdir()
    connection = db.connect(database)
    ingest.setup(connection)
    _add_used_metadata(connection, "P1")
    with (images / "P1.pkl").open("wb") as stream:
        pickle.dump(np.arange(100, dtype=np.float32).reshape(10, 10), stream)
    normalize.run(db_path=database, images_dir=images)
    first = connection.execute(
        "SELECT p01, p99 FROM histogram_norm WHERE product_id = 'P1'"
    ).fetchone()
    with (images / "P1.pkl").open("wb") as stream:
        pickle.dump(np.full((10, 10), 50, dtype=np.float32), stream)
    normalize.run(db_path=database, images_dir=images)
    second = connection.execute(
        "SELECT p01, p99 FROM histogram_norm WHERE product_id = 'P1'"
    ).fetchone()
    assert tuple(second) == tuple(first)
    pipeline.mark_dirty(connection, "normalize", product_id="P1")
    normalize.run(db_path=database, images_dir=images)
    third = connection.execute(
        "SELECT p01, p99 FROM histogram_norm WHERE product_id = 'P1'"
    ).fetchone()
    assert tuple(third) == (50, 50)


def test_cog_single_delta(small_geometry):
    image = np.zeros((10, 10), dtype=np.float32)
    image[3, 7] = 10
    row, column, spread, edge = cog.diagnostics(image)
    assert (row, column, spread, edge) == pytest.approx((3, 7, 0, 2))


def test_cog_uniform_box(small_geometry):
    image = np.zeros((10, 10), dtype=np.float32)
    image[2:6, 4:8] = 10
    row, column, spread, edge = cog.diagnostics(image)
    assert (row, column) == pytest.approx((3.5, 5.5))
    expected_spread = np.sqrt(2.5)
    assert spread == pytest.approx(expected_spread)
    assert edge == pytest.approx(3.5)


def test_cog_off_center_gaussian(small_geometry):
    rows, columns = np.indices((10, 10))
    image = np.exp(-((rows - 3) ** 2 + (columns - 6) ** 2) / 2).astype(np.float32)
    row, column, _, _ = cog.diagnostics(image)
    assert row == pytest.approx(3, abs=0.05)
    assert column == pytest.approx(6, abs=0.05)


def test_cog_spread_weights_both_terms(small_geometry):
    image = np.zeros((10, 10), dtype=np.float32)
    image[2, 2] = 10
    image[6, 8] = 10
    row, column, spread, _ = cog.diagnostics(image)
    assert (row, column) == pytest.approx((4, 5))
    assert spread == pytest.approx(np.sqrt(13))


def test_cog_zero_mass_and_failed_load_complete_with_nulls(tmp_path, small_geometry):
    assert cog.diagnostics(np.ones((10, 10), dtype=np.float32)) is None
    database = tmp_path / "cache.sqlite"
    images = tmp_path / "images"
    images.mkdir()
    connection = db.connect(database)
    ingest.setup(connection)
    _add_used_metadata(connection, "BROKEN")
    (images / "BROKEN.pkl").write_bytes(b"not a pickle")
    cog.run(db_path=database, images_dir=images)
    row = connection.execute(
        "SELECT * FROM image_cog WHERE product_id = 'BROKEN'"
    ).fetchone()
    assert tuple(row)[1:] == (None, None, None, None)
    assert db.completed_product_ids(connection, "cog") == {"BROKEN"}
