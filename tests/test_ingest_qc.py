from __future__ import annotations

import json
import pickle
from datetime import UTC, datetime

import numpy as np
import pytest

from tests.helpers import (
    build_single_product_volume,
    make_label,
    make_vicar,
)
from voyager_flyby import config, db, pipeline
from voyager_flyby.stages import ingest, qc


def test_ingest_mini_volume_smoke(tmp_path):
    database = tmp_path / "cache.sqlite"
    images = tmp_path / "images"
    source = tmp_path / "source"
    source.mkdir()
    fixture = (
        __import__("pathlib").Path(__file__).parent / "fixtures" / "mini_volume.tar.gz"
    )
    (source / fixture.name).write_bytes(fixture.read_bytes())
    ingest.run(db_path=database, source_dir=source, images_dir=images)

    connection = db.connect(database)
    rows = {
        row["product_id"]: row
        for row in connection.execute("SELECT * FROM image_metadata")
    }
    assert set(rows) == {
        "FULL_A_GEOMED",
        "FULL_B_GEOMED",
        "UNKNOWN_TIME_GEOMED",
        "HALF_GEOMED",
    }
    assert rows["UNKNOWN_TIME_GEOMED"]["image_time"] is None
    assert '"IMAGE_TIME": "UNK"' in rows["UNKNOWN_TIME_GEOMED"]["pvl_json"]
    assert (
        rows["HALF_GEOMED"]["image_lines"],
        rows["HALF_GEOMED"]["image_line_samples"],
    ) == (800, 800)
    assert '"LINES": 1000' in rows["HALF_GEOMED"]["pvl_json"]
    for product_id, shape in {
        "FULL_A_GEOMED": (1000, 1000),
        "FULL_B_GEOMED": (1000, 1000),
        "UNKNOWN_TIME_GEOMED": (1000, 1000),
        "HALF_GEOMED": (800, 800),
    }.items():
        with (images / f"{product_id}.pkl").open("rb") as stream:
            image = pickle.load(stream)
        assert image.dtype == np.float32
        assert image.shape == shape
    assert db.completed_product_ids(connection, "ingest") == set(rows)


def test_ingest_is_idempotent_and_recovers_missing_pickle(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    build_single_product_volume(
        source / "one.tar.gz",
        image=make_vicar(np.ones((10, 10), dtype=np.int16)),
    )
    monkeypatch.setattr(config, "INGEST_EXPECTED_SHAPE", (10, 10))
    database = tmp_path / "cache.sqlite"
    images = tmp_path / "images"
    ingest.run(db_path=database, source_dir=source, images_dir=images)
    first_mtime = (images / "SINGLE_GEOMED.pkl").stat().st_mtime_ns
    ingest.run(db_path=database, source_dir=source, images_dir=images)
    assert (images / "SINGLE_GEOMED.pkl").stat().st_mtime_ns == first_mtime
    (images / "SINGLE_GEOMED.pkl").unlink()
    ingest.run(db_path=database, source_dir=source, images_dir=images)
    assert (images / "SINGLE_GEOMED.pkl").is_file()


@pytest.mark.parametrize("missing", ["PRODUCT_ID", "INSTRUMENT_NAME"])
def test_ingest_missing_required_field_fails(tmp_path, missing):
    source = tmp_path / "source"
    source.mkdir()
    label = make_label(
        None if missing == "PRODUCT_ID" else "SINGLE_GEOMED",
        instrument_name=None if missing == "INSTRUMENT_NAME" else config.INSTRUMENT_NA,
    )
    build_single_product_volume(
        source / "one.tar.gz",
        label=label,
        image=make_vicar(np.zeros((10, 10), dtype=np.int16)),
    )
    with pytest.raises(ValueError, match=f"required field {missing}"):
        ingest.run(
            db_path=tmp_path / "cache.sqlite",
            source_dir=source,
            images_dir=tmp_path / "images",
        )


def test_ingest_truncated_image_fails_without_completion(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    image = make_vicar(np.zeros((10, 10), dtype=np.int16))
    build_single_product_volume(source / "one.tar.gz", image=image[:-1])
    database = tmp_path / "cache.sqlite"
    with pytest.raises(ValueError, match="payload is truncated"):
        ingest.run(
            db_path=database,
            source_dir=source,
            images_dir=tmp_path / "images",
        )
    connection = db.connect(database)
    assert db.completed_product_ids(connection, "ingest") == set()


def test_ingest_missing_matching_image_fails(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    build_single_product_volume(source / "one.tar.gz")
    with pytest.raises(ValueError, match=r"no matching \.IMG"):
        ingest.run(
            db_path=tmp_path / "cache.sqlite",
            source_dir=source,
            images_dir=tmp_path / "images",
        )


def _metadata_row(
    product_id,
    *,
    target="SATURN",
    image_time=datetime(1980, 11, 1, tzinfo=UTC),
    shape=(1000, 1000),
):
    return (
        product_id,
        target,
        config.INSTRUMENT_NA,
        image_time,
        "{}",
        shape[0],
        shape[1],
    )


def test_qc_truth_table_and_dirtying(tmp_path):
    database = tmp_path / "cache.sqlite"
    connection = db.connect(database)
    ingest.setup(connection)
    rows = [
        _metadata_row("GOOD"),
        _metadata_row("BAD"),
        _metadata_row("OFF_TARGET", target="IAPETUS"),
        _metadata_row("NULL_TARGET", target=None),
        _metadata_row("UNTIMED", image_time=None),
        _metadata_row("WRONG_SHAPE", shape=(800, 800)),
        _metadata_row("MULTIPLE", target=None, image_time=None, shape=(800, 800)),
    ]
    connection.executemany(
        """
        INSERT INTO image_metadata(
            product_id, target_name, instrument_name, image_time, pvl_json,
            image_lines, image_line_samples
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    connection.commit()
    bad_list = tmp_path / "bad.json"
    bad_list.write_text(json.dumps(["BAD", "MULTIPLE"]), encoding="utf-8")
    qc.run(db_path=database, bad_images_path=bad_list)
    actual = {
        row["product_id"]: row
        for row in connection.execute(
            """
            SELECT product_id, is_hand_flagged_bad, is_saturn_target,
                   has_image_time, is_expected_shape, is_used
            FROM image_metadata
            """
        )
    }
    assert tuple(actual["GOOD"])[1:] == (0, 1, 1, 1, 1)
    assert tuple(actual["BAD"])[1:] == (1, 1, 1, 1, 0)
    assert tuple(actual["OFF_TARGET"])[1:] == (0, 0, 1, 1, 0)
    assert tuple(actual["NULL_TARGET"])[1:] == (0, 0, 1, 1, 0)
    assert tuple(actual["UNTIMED"])[1:] == (0, 1, 0, 1, 0)
    assert tuple(actual["WRONG_SHAPE"])[1:] == (0, 1, 1, 0, 0)
    assert tuple(actual["MULTIPLE"])[1:] == (1, 0, 0, 0, 0)

    connection.execute(
        "UPDATE image_metadata SET target_name = 'IAPETUS' WHERE product_id = 'GOOD'"
    )
    connection.commit()
    qc.run(db_path=database, bad_images_path=bad_list)
    assert (
        connection.execute(
            "SELECT is_used FROM image_metadata WHERE product_id = 'GOOD'"
        ).fetchone()[0]
        == 1
    )
    pipeline.mark_dirty(connection, "qc", product_id="GOOD")
    qc.run(db_path=database, bad_images_path=bad_list)
    assert (
        connection.execute(
            "SELECT is_used FROM image_metadata WHERE product_id = 'GOOD'"
        ).fetchone()[0]
        == 0
    )


def test_bad_image_list_must_be_string_list(tmp_path):
    database = tmp_path / "cache.sqlite"
    connection = db.connect(database)
    ingest.setup(connection)
    invalid = tmp_path / "bad.json"
    invalid.write_text('{"not": "a list"}', encoding="utf-8")
    with pytest.raises(ValueError, match="JSON list of strings"):
        qc.run(db_path=database, bad_images_path=invalid)
