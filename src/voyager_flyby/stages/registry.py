"""Construction of the currently implemented pipeline stage registry."""

from pathlib import Path

from voyager_flyby.pipeline import Pipeline
from voyager_flyby.stages.cog import CogStage
from voyager_flyby.stages.horizons import HorizonsStage
from voyager_flyby.stages.ingest import IngestStage
from voyager_flyby.stages.normalize import NormalizeStage
from voyager_flyby.stages.opus import OpusStage
from voyager_flyby.stages.qc import QcStage


def build_pipeline(
    *,
    source_files_dir: Path | None = None,
    images_dir: Path | None = None,
    bad_images_path: Path | None = None,
    external_dir: Path | None = None,
    horizons_raw_path: Path | None = None,
) -> Pipeline:
    """Build a pipeline containing every stage implemented so far."""
    if horizons_raw_path is None and external_dir is not None:
        horizons_raw_path = external_dir / "horizons/state.txt"
    return Pipeline(
        [
            IngestStage(
                source_files_dir=source_files_dir,
                images_dir=images_dir,
            ),
            QcStage(bad_images_path=bad_images_path),
            OpusStage(external_dir=external_dir),
            HorizonsStage(raw_path=horizons_raw_path),
            NormalizeStage(images_dir=images_dir),
            CogStage(images_dir=images_dir),
        ]
    )
