"""Offline temporary-root integration coverage for the complete local pipeline."""

from __future__ import annotations

import hashlib
import io
import sqlite3
import subprocess
import tarfile
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest

from voyager_flyby import config
from voyager_flyby import export as export_module
from voyager_flyby.db import connect
from voyager_flyby.export import export_recipe
from voyager_flyby.pipeline import Pipeline, StageRun, StageStatus
from voyager_flyby.stages.cog import CogStage
from voyager_flyby.stages.ingest import IngestStage
from voyager_flyby.stages.normalize import NormalizeStage
from voyager_flyby.stages.qc import QcStage

USED_PRODUCT = "E2E_USED_GEOMED"
UNUSED_PRODUCT = "E2E_UNUSED_GEOMED"


def test_temporary_root_pipeline_resumability_recovery_and_export(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_root = tmp_path / "project"
    source_dir = project_root / "source_files"
    cache_dir = project_root / "data/cache"
    images_dir = cache_dir / "images"
    external_dir = project_root / "data/external"
    output_dir = project_root / "output"
    inputs_dir = project_root / "data/inputs"
    bad_images_path = inputs_dir / "saturn_bad_images.json"
    external_dir.mkdir(parents=True)
    inputs_dir.mkdir(parents=True)
    bad_images_path.write_text("[]\n", encoding="utf-8")
    _build_volume(source_dir / "nested/e2e_volume.tar.gz")

    monkeypatch.setattr(config, "PROJECT_ROOT", project_root)
    monkeypatch.setattr(config, "DB_PATH", cache_dir / "voyager_cache.sqlite")
    monkeypatch.setattr(config, "IMAGES_DIR", images_dir)
    monkeypatch.setattr(config, "EXTERNAL_DIR", external_dir)
    monkeypatch.setattr(config, "SOURCE_FILES_DIR", source_dir)
    monkeypatch.setattr(config, "SATURN_BAD_IMAGES_JSON", bad_images_path)

    source_before = _file_snapshot(source_dir)
    inputs_before = _file_snapshot(inputs_dir)
    project_before = _file_snapshot(project_root)
    connection = connect()
    pipeline = Pipeline(
        [
            IngestStage(),
            QcStage(),
            NormalizeStage(),
            CogStage(),
        ]
    )

    try:
        ingest_run = pipeline.run(connection, "ingest")
        qc_run = pipeline.run(connection, "qc")
        normalize_run = pipeline.run(connection, "normalize")
        cog_run = pipeline.run(connection, "cog")

        assert ingest_run == (StageRun("ingest", (UNUSED_PRODUCT, USED_PRODUCT)),)
        assert qc_run == (
            StageRun("ingest", ()),
            StageRun("qc", (UNUSED_PRODUCT, USED_PRODUCT)),
        )
        assert normalize_run == (
            StageRun("ingest", ()),
            StageRun("qc", ()),
            StageRun("normalize", (USED_PRODUCT,)),
        )
        assert cog_run == (
            StageRun("ingest", ()),
            StageRun("qc", ()),
            StageRun("cog", (USED_PRODUCT,)),
        )
        assert pipeline.status(connection) == _complete_status()
        _assert_stage_outputs(connection)

        for stage_name in ("ingest", "qc", "normalize", "cog"):
            assert all(
                not stage_run.processed_product_ids
                for stage_run in pipeline.run(connection, stage_name)
            )

        dirty_one = pipeline.mark_dirty(
            connection,
            "normalize",
            product_id=USED_PRODUCT,
        )
        assert dirty_one.deleted_by_stage == (("normalize", 1),)
        assert pipeline.run(connection, "normalize") == (
            StageRun("ingest", ()),
            StageRun("qc", ()),
            StageRun("normalize", (USED_PRODUCT,)),
        )

        cascaded = pipeline.mark_dirty(
            connection,
            "ingest",
            product_id=USED_PRODUCT,
            cascade=True,
        )
        assert cascaded.deleted_by_stage == (
            ("ingest", 1),
            ("qc", 1),
            ("opus", 0),
            ("horizons", 0),
            ("normalize", 1),
            ("cog", 1),
        )
        assert pipeline.status(connection) == (
            StageStatus("ingest", done=1, pending=1, total=2),
            StageStatus("qc", done=1, pending=1, total=2),
            StageStatus("normalize", done=0, pending=1, total=1),
            StageStatus("cog", done=0, pending=1, total=1),
        )
        assert pipeline.run(connection, "normalize") == (
            StageRun("ingest", (USED_PRODUCT,)),
            StageRun("qc", (USED_PRODUCT,)),
            StageRun("normalize", (USED_PRODUCT,)),
        )
        assert pipeline.run(connection, "cog") == (
            StageRun("ingest", ()),
            StageRun("qc", ()),
            StageRun("cog", (USED_PRODUCT,)),
        )
        assert pipeline.status(connection) == _complete_status()

        missing_pickle = images_dir / f"{USED_PRODUCT}.pkl"
        missing_pickle.unlink()
        assert pipeline.status(connection)[0] == StageStatus(
            "ingest",
            done=1,
            pending=1,
            total=2,
            missing_artifacts=(USED_PRODUCT,),
        )
        assert pipeline.run(connection, "cog") == (
            StageRun("ingest", (USED_PRODUCT,)),
            StageRun("qc", ()),
            StageRun("cog", ()),
        )
        assert missing_pickle.is_file()
        assert pipeline.status(connection) == _complete_status()

        ffmpeg_calls: list[tuple[list[str], Path, bool]] = []

        def fake_ffmpeg(
            arguments: list[str],
            *,
            cwd: Path,
            check: bool,
        ) -> subprocess.CompletedProcess[str]:
            ffmpeg_calls.append((arguments, cwd, check))
            (cwd / "video.mp4").write_bytes(b"mock mp4")
            return subprocess.CompletedProcess(arguments, 0)

        monkeypatch.setattr(export_module.subprocess, "run", fake_ffmpeg)
        export_result = export_recipe(
            connection,
            "basic",
            images_dir=images_dir,
            output_dir=output_dir,
            invoked_at=datetime(2026, 8, 4, tzinfo=UTC),
            ffmpeg_executable="mock-ffmpeg",
        )

        assert export_result.frame_count == 1
        assert export_result.run_dir == output_dir / "export_basic_20260804_000000"
        assert (export_result.images_dir / "image_00000.png").is_file()
        assert export_result.video_path.read_bytes() == b"mock mp4"
        assert ffmpeg_calls == [
            (
                [
                    "mock-ffmpeg",
                    "-y",
                    "-framerate",
                    str(config.EXPORT_FRAMERATE),
                    "-i",
                    "images/image_%05d.png",
                    *config.EXPORT_FFMPEG_ARGS,
                    "video.mp4",
                ],
                export_result.run_dir,
                True,
            )
        ]
    finally:
        connection.close()

    assert _file_snapshot(source_dir) == source_before
    assert _file_snapshot(inputs_dir) == inputs_before
    assert not tuple(external_dir.iterdir())
    created_files = _file_snapshot(project_root).keys() - project_before.keys()
    allowed_roots = (cache_dir, external_dir, output_dir)
    assert created_files
    assert all(
        any((project_root / relative).is_relative_to(root) for root in allowed_roots)
        for relative in created_files
    )


def _complete_status() -> tuple[StageStatus, ...]:
    return (
        StageStatus("ingest", done=2, pending=0, total=2),
        StageStatus("qc", done=2, pending=0, total=2),
        StageStatus("normalize", done=1, pending=0, total=1),
        StageStatus("cog", done=1, pending=0, total=1),
    )


def _assert_stage_outputs(connection: sqlite3.Connection) -> None:
    metadata = connection.execute(
        "SELECT product_id, is_used FROM image_metadata ORDER BY product_id"
    ).fetchall()
    assert [(row["product_id"], row["is_used"]) for row in metadata] == [
        (UNUSED_PRODUCT, 0),
        (USED_PRODUCT, 1),
    ]
    assert (
        connection.execute("SELECT product_id FROM histogram_norm").fetchone()[0]
        == USED_PRODUCT
    )
    cog = connection.execute(
        """
        SELECT product_id, cog_row, cog_col, cog_spread_px, cog_edge_dist_px
        FROM image_cog
        """
    ).fetchone()
    assert cog["product_id"] == USED_PRODUCT
    assert all(cog[column] is not None for column in cog.keys()[1:])


def _build_volume(archive_path: Path) -> None:
    used_image = np.zeros(config.INGEST_EXPECTED_SHAPE, dtype=np.int16)
    used_image[400:600, 400:600] = 100
    unused_image = np.full((8, 8), 25, dtype=np.int16)
    members = (
        (
            f"VOL/DATA/A/{USED_PRODUCT}.LBL",
            _pvl_label(
                USED_PRODUCT,
                target="SATURN",
                instrument=config.INSTRUMENT_NA,
                image_time="1980-10-01T00:00:00Z",
            ),
        ),
        (f"VOL/DATA/A/{USED_PRODUCT}.IMG", _vicar_image(used_image)),
        (
            f"VOL/DATA/B/{UNUSED_PRODUCT}.LBL",
            _pvl_label(
                UNUSED_PRODUCT,
                target="IAPETUS",
                instrument=config.INSTRUMENT_WA,
                image_time="1980-11-12T00:00:00Z",
            ),
        ),
        (f"VOL/DATA/B/{UNUSED_PRODUCT}.IMG", _vicar_image(unused_image)),
    )
    _write_tar(archive_path, members)


def _pvl_label(
    product_id: str,
    *,
    target: str,
    instrument: str,
    image_time: str,
) -> bytes:
    return (
        "\n".join(
            (
                "PDS_VERSION_ID = PDS3",
                f'PRODUCT_ID = "{product_id}"',
                f'IMAGE_ID = "{product_id}"',
                f'TARGET_NAME = "{target}"',
                f'INSTRUMENT_NAME = "{instrument}"',
                'FILTER_NAME = "CLEAR"',
                f'IMAGE_TIME = "{image_time}"',
                "EXPOSURE_DURATION = 1.0 <SECONDS>",
                'SCAN_MODE_ID = "3:1"',
                'GAIN_MODE_ID = "LOW"',
                'EDIT_MODE_ID = "1:1"',
                "LINES = 1000",
                "LINE_SAMPLES = 1000",
                "END",
            )
        )
        + "\n"
    ).encode("ascii")


def _vicar_image(image: np.ndarray) -> bytes:
    lines, samples = image.shape
    record_size = samples * 2
    label_size = record_size * ((512 + record_size - 1) // record_size)
    fields = (
        f"LBLSIZE={label_size} FORMAT='HALF' TYPE='IMAGE' "
        f"RECSIZE={record_size} ORG='BSQ' NL={lines} NS={samples} NB=1 "
        f"N1={samples} N2={lines} N3=1 NBB=0 NLB=0 INTFMT='HIGH'"
    ).encode("ascii")
    label = fields.ljust(label_size, b" ")
    return label + np.asarray(image, dtype=">i2").tobytes(order="C")


def _write_tar(path: Path, members: Iterable[tuple[str, bytes]]) -> None:
    path.parent.mkdir(parents=True)
    with tarfile.open(path, mode="w:gz") as archive:
        for name, data in members:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mtime = 0
            info.mode = 0o644
            archive.addfile(info, io.BytesIO(data))


def _file_snapshot(root: Path) -> dict[Path, str]:
    if not root.exists():
        return {}
    return {
        path.relative_to(root): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }
