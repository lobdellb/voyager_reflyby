from __future__ import annotations

import json
import shutil
from pathlib import Path

from voyager_flyby import config
from voyager_flyby.db import connect
from voyager_flyby.export import export_basic
from voyager_flyby.pipeline import RunStats, mark_dirty
from voyager_flyby.stages.cog import CogStage
from voyager_flyby.stages.horizons import HorizonsStage
from voyager_flyby.stages.ingest import IngestStage
from voyager_flyby.stages.normalize import NormalizeStage
from voyager_flyby.stages.opus import OpusStage
from voyager_flyby.stages.qc import QcStage

FIXTURES = Path(__file__).parent / "fixtures"


def test_fixture_pipeline_resume_cascade_and_export(
    tmp_path: Path,
    monkeypatch,
) -> None:
    source = tmp_path / "source"
    source.mkdir()
    shutil.copyfile(
        FIXTURES / "mini_volume.tar.gz",
        source / "mini_volume.tar.gz",
    )
    images = tmp_path / "images"
    external = tmp_path / "external"
    bad_list = tmp_path / "bad.json"
    bad_list.write_text("[]", encoding="utf-8")
    connection = connect(":memory:")

    ingest = IngestStage(source_dir=source, images_dir=images)
    qc = QcStage(bad_images_path=bad_list)
    opus = OpusStage(external_dir=external)
    horizons = HorizonsStage(external_dir=external)
    normalize = NormalizeStage(images_dir=images)
    cog = CogStage(images_dir=images)

    assert ingest.run(connection) == RunStats(processed=3, skipped=0)
    assert qc.run(connection) == RunStats(processed=3, skipped=0)

    empty_opus = {
        "start_obs": 1,
        "limit": 2,
        "count": 0,
        "available": 0,
        "page": [],
    }
    opus_dir = external / "opus"
    opus_dir.mkdir(parents=True)
    for product_id in (
        "FULL_GEOMED.IMG",
        "UNKNOWN_TIME_GEOMED.IMG",
        "ODD_GEOMED.IMG",
    ):
        (opus_dir / f"{product_id}.json").write_text(
            json.dumps(empty_opus),
            encoding="utf-8",
        )
    horizons_path = external / "horizons/state.txt"
    horizons_path.parent.mkdir(parents=True)
    shutil.copyfile(FIXTURES / "horizons_vectors.txt", horizons_path)

    assert opus.run(connection) == RunStats(processed=3, skipped=0)
    assert horizons.run(connection) == RunStats(processed=1, skipped=0)
    assert normalize.run(connection) == RunStats(processed=1, skipped=0)
    assert cog.run(connection) == RunStats(processed=1, skipped=0)

    assert ingest.run(connection) == RunStats(processed=0, skipped=3)
    assert qc.run(connection) == RunStats(processed=0, skipped=3)
    assert opus.run(connection) == RunStats(processed=0, skipped=3)
    assert horizons.run(connection) == RunStats(processed=0, skipped=1)
    assert normalize.run(connection) == RunStats(processed=0, skipped=1)
    assert cog.run(connection) == RunStats(processed=0, skipped=1)

    deleted = mark_dirty(
        connection,
        "ingest",
        product_id="FULL_GEOMED.IMG",
        cascade=True,
    )
    assert deleted == {
        "ingest": 1,
        "qc": 1,
        "opus": 1,
        "horizons": 1,
        "normalize": 1,
        "cog": 1,
    }
    assert ingest.run(connection) == RunStats(processed=1, skipped=2)
    assert qc.run(connection) == RunStats(processed=1, skipped=2)
    assert opus.run(connection) == RunStats(processed=1, skipped=2)
    assert horizons.run(connection) == RunStats(processed=1, skipped=0)
    assert normalize.run(connection) == RunStats(processed=1, skipped=0)
    assert cog.run(connection) == RunStats(processed=1, skipped=0)

    connection.execute(
        """
        UPDATE image_metadata SET instrument_name = ?
        WHERE product_id = 'FULL_GEOMED.IMG'
        """,
        (config.INSTRUMENT_WA,),
    )
    connection.commit()
    database = tmp_path / "pipeline.sqlite"
    destination = connect(database)
    connection.backup(destination)
    destination.close()
    monkeypatch.setattr(config, "EXPORT_CANVAS_SIZE", 1000)
    monkeypatch.setattr(config, "EXPORT_SOURCE_SIZE", 1000)
    ffmpeg_calls = []

    export_dir = export_basic(
        db_path=database,
        images_dir=images,
        output_root=tmp_path / "output",
        runner=lambda command, check: ffmpeg_calls.append((command, check)),
    )

    assert (export_dir / "images/image_00000.png").is_file()
    assert len(ffmpeg_calls) == 1
