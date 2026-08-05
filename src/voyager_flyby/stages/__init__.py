"""Tracked pipeline stages and their canonical registry."""

from voyager_flyby.stages.cog import CogStage
from voyager_flyby.stages.horizons import HorizonsStage
from voyager_flyby.stages.ingest import IngestStage
from voyager_flyby.stages.normalize import NormalizeStage
from voyager_flyby.stages.opus import OpusStage
from voyager_flyby.stages.qc import QcStage
from voyager_flyby.stages.registry import build_pipeline

__all__ = [
    "CogStage",
    "HorizonsStage",
    "IngestStage",
    "NormalizeStage",
    "OpusStage",
    "QcStage",
    "build_pipeline",
]
