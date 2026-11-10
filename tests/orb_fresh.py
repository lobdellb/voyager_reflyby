"""Run the six ORB alignment stages (turn 40) on a test database, for real.

The fixtures' images are small synthetic pickles, so this takes a second or two
(two worker pools start). Used wherever a test needs the film's geometry to be
current: since turn 40 the export refuses a render until every ORB stage is.
"""

from __future__ import annotations

from pathlib import Path

from voyager_flyby import pipeline
from voyager_flyby.stages.orb_blemishes import OrbBlemishesStage
from voyager_flyby.stages.orb_features import OrbFeaturesStage
from voyager_flyby.stages.orb_links import OrbLinksStage
from voyager_flyby.stages.orb_matches import OrbMatchesStage
from voyager_flyby.stages.orb_solve import OrbSolveStage
from voyager_flyby.stages.rotation_fix import RotationFixStage


def alignment_stages(images_dir: Path) -> dict:
    stages = [
        OrbFeaturesStage(images_dir),
        OrbBlemishesStage(),
        OrbMatchesStage(),
        RotationFixStage(images_dir),
        OrbLinksStage(),
        OrbSolveStage(),
    ]
    return {s.name: s for s in stages}


def run_alignment(conn, images_dir: Path) -> None:
    stages = alignment_stages(images_dir)
    pipeline.run_stages(conn, list(stages), stages, yes=True)
