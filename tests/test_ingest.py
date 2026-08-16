from __future__ import annotations

import io
import json
import pickle
import shutil
import tarfile
from pathlib import Path

import numpy as np
import pytest

from tests.helpers import make_pvl_label, make_vicar
from voyager_flyby import config
from voyager_flyby.db import connect
from voyager_flyby.io.pvl import PvlError
from voyager_flyby.io.vicar import VicarError
from voyager_flyby.pipeline import RunStats
from voyager_flyby.stages.ingest import IngestStage

FIXTURE = Path(__file__).parent / "fixtures/mini_volume.tar.gz"


def _source_with_fixture(tmp_path: Path) -> Path:
    source = tmp_path / "source"
    source.mkdir()
    shutil.copyfile(FIXTURE, source / FIXTURE.name)
    return source


def _add_bytes(archive: tarfile.TarFile, name: str, payload: bytes) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(payload)
    archive.addfile(info, io.BytesIO(payload))


def test_ingest_records_readable_content_and_filters_archive(tmp_path: Path) -> None:
    source = _source_with_fixture(tmp_path)
    images = tmp_path / "images"
    connection = connect(":memory:")
    stage = IngestStage(source_dir=source, images_dir=images)

    stats = stage.run(connection)

    rows = {
        row["product_id"]: row
        for row in connection.execute(
            """
            SELECT product_id, target_name, image_time, pvl_json,
                   image_lines, image_line_samples
            FROM image_metadata
            """
        )
    }
    assert stats == RunStats(processed=3, skipped=0)
    assert set(rows) == {
        "FULL_GEOMED.IMG",
        "UNKNOWN_TIME_GEOMED.IMG",
        "ODD_GEOMED.IMG",
    }
    assert rows["UNKNOWN_TIME_GEOMED.IMG"]["image_time"] is None
    assert json.loads(rows["UNKNOWN_TIME_GEOMED.IMG"]["pvl_json"])["IMAGE_TIME"] == (
        "UNK"
    )
    assert (
        rows["ODD_GEOMED.IMG"]["image_lines"],
        rows["ODD_GEOMED.IMG"]["image_line_samples"],
    ) == (800, 800)

    for product_id, shape in (
        ("FULL_GEOMED.IMG", (1000, 1000)),
        ("UNKNOWN_TIME_GEOMED.IMG", (1000, 1000)),
        ("ODD_GEOMED.IMG", (800, 800)),
    ):
        with (images / f"{product_id}.pkl").open("rb") as handle:
            image = pickle.load(handle)  # noqa: S301 - trusted pipeline fixture
        assert image.shape == shape
        assert image.dtype == np.float32


def test_ingest_is_resumable_and_repairs_missing_pickle(tmp_path: Path) -> None:
    source = _source_with_fixture(tmp_path)
    images = tmp_path / "images"
    connection = connect(":memory:")
    stage = IngestStage(source_dir=source, images_dir=images)

    first = stage.run(connection)
    second = stage.run(connection)
    (images / "ODD_GEOMED.IMG.pkl").unlink()
    repaired = stage.run(connection)

    assert first == RunStats(processed=3, skipped=0)
    assert second == RunStats(processed=0, skipped=3)
    assert repaired == RunStats(processed=1, skipped=2)
    assert (images / "ODD_GEOMED.IMG.pkl").is_file()


def test_missing_required_field_fails_ingest(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    archive_path = source / "bad.tar.gz"
    label = f'INSTRUMENT_NAME = "{config.INSTRUMENT_NA}"\nTARGET_NAME = "SATURN"\nEND\n'
    with tarfile.open(archive_path, "w:gz") as archive:
        _add_bytes(
            archive,
            "BAD/DATA/C00000XX/MISSING_GEOMED.LBL",
            label.encode(),
        )

    with pytest.raises(PvlError, match="PRODUCT_ID"):
        IngestStage(source_dir=source, images_dir=tmp_path / "images").run(
            connect(":memory:")
        )


def test_truncated_vicar_fails_ingest(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    archive_path = source / "bad.tar.gz"
    product_id = "TRUNCATED_GEOMED.IMG"
    label = make_pvl_label(
        product_id=product_id,
        instrument_name=config.INSTRUMENT_NA,
    )
    image = make_vicar(np.ones((4, 4), dtype=np.int16))[:-1]
    with tarfile.open(archive_path, "w:gz") as archive:
        base = "BAD/DATA/C00000XX/TRUNCATED_GEOMED"
        _add_bytes(archive, f"{base}.LBL", label.encode())
        _add_bytes(archive, f"{base}.IMG", image)

    with pytest.raises(VicarError, match="truncated"):
        IngestStage(source_dir=source, images_dir=tmp_path / "images").run(
            connect(":memory:")
        )
