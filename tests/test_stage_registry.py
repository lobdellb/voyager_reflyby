"""Tests for the canonical stage registry."""

from pathlib import Path

from voyager_flyby.db import connect
from voyager_flyby.pipeline import Pipeline, StageStatus
from voyager_flyby.stages import (
    CogStage,
    HorizonsStage,
    IngestStage,
    NormalizeStage,
    OpusStage,
    QcStage,
    build_pipeline,
)


def test_registry_exports_all_implemented_stages() -> None:
    assert IngestStage.name == "ingest"
    assert QcStage.name == "qc"
    assert OpusStage.name == "opus"
    assert HorizonsStage.name == "horizons"
    assert NormalizeStage.name == "normalize"
    assert CogStage.name == "cog"


def test_build_pipeline_registers_normalize_with_safe_paths(
    tmp_path: Path,
) -> None:
    source_files_dir = tmp_path / "source"
    images_dir = tmp_path / "images"
    bad_images_path = tmp_path / "bad.json"
    external_dir = tmp_path / "external"
    source_files_dir.mkdir()
    bad_images_path.write_text("[]", encoding="utf-8")
    connection = connect(":memory:")

    pipeline = build_pipeline(
        source_files_dir=source_files_dir,
        images_dir=images_dir,
        bad_images_path=bad_images_path,
        external_dir=external_dir,
    )

    assert isinstance(pipeline, Pipeline)
    assert pipeline.status(connection) == (
        StageStatus("ingest", 0, 0, 0),
        StageStatus("qc", 0, 0, 0),
        StageStatus("opus", 0, 0, 0),
        StageStatus("horizons", 0, 1, 1),
        StageStatus("normalize", 0, 0, 0),
        StageStatus("cog", 0, 0, 0),
    )
