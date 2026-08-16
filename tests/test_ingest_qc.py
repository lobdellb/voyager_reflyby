from __future__ import annotations

import json
import pickle
import shutil
import tarfile
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest

from tests.conftest import (
    add_tar_bytes,
    insert_metadata,
    pds_label,
    vicar_bytes,
)
from voyager_flyby import config
from voyager_flyby.db import connect
from voyager_flyby.stages import ingest, qc


def test_mini_volume_ingest_and_resume(isolated_paths: Path) -> None:
    archive = Path(config.SOURCE_FILES_DIR) / "mini_volume.tar.gz"
    shutil.copyfile(
        Path(__file__).parent / "fixtures" / "mini_volume.tar.gz",
        archive,
    )

    assert ingest.run() == 3
    assert ingest.run() == 0

    connection = connect()
    rows = {
        row["product_id"]: row
        for row in connection.execute(
            "SELECT * FROM image_metadata ORDER BY product_id"
        )
    }
    assert set(rows) == {
        "GOOD_GEOMED.IMG",
        "UNTIMED_GEOMED.IMG",
        "SMALL_GEOMED.IMG",
    }
    assert rows["UNTIMED_GEOMED.IMG"]["image_time"] is None
    assert '"IMAGE_TIME": "UNK"' in rows["UNTIMED_GEOMED.IMG"]["pvl_json"]
    assert (
        rows["SMALL_GEOMED.IMG"]["image_lines"],
        rows["SMALL_GEOMED.IMG"]["image_line_samples"],
    ) == (800, 800)

    for product_id, expected_shape in {
        "GOOD_GEOMED.IMG": (1000, 1000),
        "UNTIMED_GEOMED.IMG": (1000, 1000),
        "SMALL_GEOMED.IMG": (800, 800),
    }.items():
        with (Path(config.IMAGES_DIR) / f"{product_id}.pkl").open("rb") as stream:
            image = pickle.load(stream)
        assert image.shape == expected_shape
        assert image.dtype == np.float32

    missing = Path(config.IMAGES_DIR) / "GOOD_GEOMED.IMG.pkl"
    missing.unlink()
    assert ingest.run() == 1
    assert missing.is_file()


def test_missing_required_field_stops_ingest(isolated_paths: Path) -> None:
    archive_path = Path(config.SOURCE_FILES_DIR) / "bad.tar.gz"
    with tarfile.open(archive_path, "w:gz") as archive:
        add_tar_bytes(
            archive,
            "VOL/DATA/X/BAD_GEOMED.LBL",
            pds_label("BAD_GEOMED.IMG", instrument=None),
        )
    with pytest.raises(Exception, match="INSTRUMENT_NAME"):
        ingest.run()


def test_truncated_vicar_stops_ingest(isolated_paths: Path) -> None:
    archive_path = Path(config.SOURCE_FILES_DIR) / "bad.tar.gz"
    with tarfile.open(archive_path, "w:gz") as archive:
        add_tar_bytes(
            archive,
            "VOL/DATA/X/BAD_GEOMED.LBL",
            pds_label("BAD_GEOMED.IMG"),
        )
        add_tar_bytes(
            archive,
            "VOL/DATA/X/BAD_GEOMED.IMG",
            vicar_bytes((10, 10))[:-1],
        )
    with pytest.raises(Exception, match="truncated"):
        ingest.run()


def test_qc_truth_table(isolated_paths: Path) -> None:
    connection = connect()
    rows = [
        ("GOOD", "SATURN", datetime(1980, 1, 1, tzinfo=UTC), (1000, 1000)),
        ("BAD", "SATURN", datetime(1980, 1, 1, tzinfo=UTC), (1000, 1000)),
        ("OFF_TARGET", None, datetime(1980, 1, 1, tzinfo=UTC), (1000, 1000)),
        ("UNTIMED", "SATURN", None, (1000, 1000)),
        ("SMALL", "SATURN", datetime(1980, 1, 1, tzinfo=UTC), (800, 800)),
        ("ALL_FAIL", "IAPETUS", None, (800, 800)),
    ]
    for product, target, timestamp, shape in rows:
        insert_metadata(
            connection,
            product,
            target=target,
            image_time=timestamp,
            shape=shape,
        )
    Path(config.SATURN_BAD_IMAGES_JSON).write_text(
        json.dumps(["BAD", "ALL_FAIL"]),
        encoding="utf-8",
    )
    connection.close()

    assert qc.run() == len(rows)
    assert qc.run() == 0
    connection = connect()
    result = {
        row["product_id"]: tuple(
            row[key]
            for key in (
                "is_hand_flagged_bad",
                "is_saturn_target",
                "has_image_time",
                "is_expected_shape",
                "is_used",
            )
        )
        for row in connection.execute("SELECT * FROM image_metadata")
    }
    assert result["GOOD"] == (0, 1, 1, 1, 1)
    assert result["BAD"] == (1, 1, 1, 1, 0)
    assert result["OFF_TARGET"] == (0, 0, 1, 1, 0)
    assert result["UNTIMED"] == (0, 1, 0, 1, 0)
    assert result["SMALL"] == (0, 1, 1, 0, 0)
    assert result["ALL_FAIL"] == (1, 0, 0, 0, 0)
