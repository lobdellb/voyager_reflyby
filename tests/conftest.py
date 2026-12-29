import shutil
import sys
from pathlib import Path

import pytest

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
sys.path.insert(0, str(FIXTURES_DIR))

from make_fixtures import MINI_VOLUME, build_mini_volume  # noqa: E402

from voyager_flyby import db  # noqa: E402


@pytest.fixture
def conn():
    connection = db.connect(":memory:")
    yield connection
    connection.close()


@pytest.fixture(scope="session")
def mini_volume_path() -> Path:
    if not MINI_VOLUME.exists():
        build_mini_volume()
    return MINI_VOLUME


@pytest.fixture
def source_dir(tmp_path, mini_volume_path) -> Path:
    """A source_files-like directory containing only the mini volume."""
    src = tmp_path / "source_files"
    src.mkdir()
    shutil.copy(mini_volume_path, src / "VGISS_MINI.tar.gz")
    return src


@pytest.fixture
def images_dir(tmp_path) -> Path:
    d = tmp_path / "images"
    d.mkdir()
    return d


def fixture_bytes(name: str) -> bytes:
    return (FIXTURES_DIR / name).read_bytes()


def fixture_text(name: str) -> str:
    return (FIXTURES_DIR / name).read_text()


def run_alignment(conn, images_dir: Path) -> None:
    """Run the six ORB alignment stages (turn 40) on a test database, for real.

    The fixtures' images are small synthetic pickles, so this takes a second or
    two (two worker pools start). Used wherever a test needs the film's geometry
    to be current: since turn 40 the export refuses a render until every ORB
    stage is.
    """
    from voyager_flyby import pipeline
    from voyager_flyby.stages.orb_blemishes import OrbBlemishesStage
    from voyager_flyby.stages.orb_features import OrbFeaturesStage
    from voyager_flyby.stages.orb_links import OrbLinksStage
    from voyager_flyby.stages.orb_matches import OrbMatchesStage
    from voyager_flyby.stages.orb_solve import OrbSolveStage
    from voyager_flyby.stages.rotation_fix import RotationFixStage

    stages = {
        s.name: s
        for s in (
            OrbFeaturesStage(images_dir),
            OrbBlemishesStage(),
            OrbMatchesStage(),
            RotationFixStage(images_dir),
            OrbLinksStage(),
            OrbSolveStage(),
        )
    }
    pipeline.run_stages(conn, list(stages), stages, yes=True)
