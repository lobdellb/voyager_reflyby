from __future__ import annotations

import json
import pickle
import shutil
from pathlib import Path

import numpy as np
import pytest

from tests.fixture_factory import build_mini_volume, insert_metadata
from voyager_flyby import config, db, images, pipeline
from voyager_flyby.stages import cog, ingest, normalize, qc


def _install_volume():
    source = Path(__file__).parent / "fixtures" / "mini_volume.tar.gz"
    if not source.exists():
        build_mini_volume(source)
    shutil.copy(source, config.SOURCE_FILES_DIR / source.name)


def test_ingest_filters_decodes_and_resumes(connection):
    _install_volume()
    assert ingest.input_ids(connection) == [
        "A_GEOMED.IMG",
        "B_GEOMED.IMG",
        "C_GEOMED.IMG",
    ]
    assert ingest.run(connection) == 3
    rows = connection.execute(
        "SELECT * FROM image_metadata ORDER BY product_id"
    ).fetchall()
    assert [row["product_id"] for row in rows] == [
        "A_GEOMED.IMG",
        "B_GEOMED.IMG",
        "C_GEOMED.IMG",
    ]
    assert rows[0]["image_time"].tzinfo is not None
    assert rows[0]["is_used"] is None
    for row in rows:
        with images.image_path(row["product_id"]).open("rb") as handle:
            image = pickle.load(handle)
        assert image.shape == (1000, 1000)
        assert image.dtype == np.float32
    assert ingest.run(connection) == 0

    images.image_path("A_GEOMED.IMG").unlink()
    assert ingest.run(connection) == 1
    assert images.image_path("A_GEOMED.IMG").is_file()


def test_non_geomed_record_does_not_require_instrument_metadata():
    assert ingest._record({"PRODUCT_ID": "A_CALIB.IMG"}) is None


def test_unknown_image_time_is_skipped_with_warning(caplog):
    label = {
        "PRODUCT_ID": "DARK_GEOMED.IMG",
        "INSTRUMENT_NAME": config.INSTRUMENT_NA,
        "IMAGE_TIME": "UNK",
    }
    with caplog.at_level("WARNING"):
        assert ingest._record(label) is None
    assert "DARK_GEOMED.IMG because IMAGE_TIME is UNK" in caplog.text


def test_configured_ingest_exclusion_is_skipped_before_metadata_validation(caplog):
    label = {"PRODUCT_ID": "BROKEN_GEOMED.IMG"}
    exclusions = {"BROKEN_GEOMED.IMG": "embedded dimensions contradict label"}
    with caplog.at_level("WARNING"):
        assert ingest._record(label, exclusions) is None
    assert "BROKEN_GEOMED.IMG: embedded dimensions contradict label" in caplog.text


@pytest.mark.parametrize("value", [[], {"BROKEN_GEOMED.IMG": ""}])
def test_ingest_exclusions_require_product_reason_mapping(value):
    config.INGEST_EXCLUSIONS_JSON.write_text(json.dumps(value), encoding="utf-8")
    with pytest.raises(ValueError, match="mapping product IDs"):
        ingest._load_exclusions()


def test_qc_truth_table_and_dirty_rerun(connection, bad_products):
    insert_metadata(connection, "BAD.IMG")
    insert_metadata(connection, "GOOD.IMG")
    insert_metadata(connection, "OTHER.IMG", target="TITAN")
    bad_products("BAD.IMG")
    assert qc.run(connection) == 3
    flags = {
        row["product_id"]: (
            row["is_hand_flagged_bad"],
            row["is_saturn_target"],
            row["is_used"],
        )
        for row in connection.execute("SELECT * FROM image_metadata")
    }
    assert flags == {
        "BAD.IMG": (1, 1, 0),
        "GOOD.IMG": (0, 1, 1),
        "OTHER.IMG": (0, 0, 0),
    }
    assert qc.run(connection) == 0
    bad_products("GOOD.IMG")
    pipeline.dirty(connection, "qc")
    assert qc.run(connection) == 3
    assert (
        connection.execute(
            "SELECT is_used FROM image_metadata WHERE product_id = 'GOOD.IMG'"
        ).fetchone()[0]
        == 0
    )


def test_normalize_known_thresholds(connection, monkeypatch):
    insert_metadata(connection, "NORM.IMG")
    config.IMAGES_DIR.mkdir()
    image = np.arange(1_000_000, dtype=np.float32).reshape(1000, 1000)
    with images.image_path("NORM.IMG").open("wb") as handle:
        pickle.dump(image, handle, protocol=5)
    monkeypatch.setattr(config, "NORMALIZE_BORDER_MARGIN_PX", 0)
    assert normalize.run(connection) == 1
    row = connection.execute("SELECT * FROM histogram_norm").fetchone()
    expected = np.percentile(image, (1, 99))
    assert row["p01"] == pytest.approx(expected[0])
    assert row["p99"] == pytest.approx(expected[1])
    assert normalize.run(connection) == 0


@pytest.mark.parametrize(
    ("image", "expected_row", "expected_col"),
    [
        (np.pad(np.array([[1.0]], dtype=np.float32), ((2, 7), (4, 5))), 2.0, 4.0),
        (
            np.pad(np.ones((2, 4), dtype=np.float32), ((2, 6), (3, 3))),
            2.5,
            4.5,
        ),
    ],
)
def test_cog_known_centroids(image, expected_row, expected_col, monkeypatch):
    monkeypatch.setattr(config, "NORMALIZE_BORDER_MARGIN_PX", 0)
    monkeypatch.setattr(config, "NORMALIZE_PERCENTILES", (0.0, 100.0))
    result = cog.calculate(image)
    assert result is not None
    assert result[0] == pytest.approx(expected_row)
    assert result[1] == pytest.approx(expected_col)


def test_cog_gaussian_spread_and_degenerate(monkeypatch):
    monkeypatch.setattr(config, "NORMALIZE_BORDER_MARGIN_PX", 0)
    monkeypatch.setattr(config, "NORMALIZE_PERCENTILES", (0.0, 100.0))
    rows, columns = np.indices((101, 101))
    image = np.exp(-((rows - 30) ** 2 + (columns - 70) ** 2) / (2 * 5**2)).astype(
        np.float32
    )
    result = cog.calculate(image)
    assert result is not None
    assert result[0] == pytest.approx(30, abs=0.05)
    assert result[1] == pytest.approx(70, abs=0.05)
    assert result[2] == pytest.approx(np.sqrt(2) * 5, abs=0.1)
    assert cog.calculate(np.zeros((10, 10), dtype=np.float32)) is None


def test_cog_records_nulls_for_missing_pickle(connection):
    insert_metadata(connection, "MISSING.IMG")
    assert cog.run(connection) == 1
    row = connection.execute("SELECT * FROM image_cog").fetchone()
    assert row["cog_row"] is None
    assert db.completed_product_ids(connection, "cog") == {"MISSING.IMG"}
