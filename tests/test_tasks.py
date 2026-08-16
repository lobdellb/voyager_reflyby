from __future__ import annotations

from pathlib import Path

import pytest

import tasks
from voyager_flyby import config


def _pre_names(task) -> list[str]:
    return [dependency.name for dependency in task.pre]


def test_stage_dependencies_are_declared() -> None:
    assert _pre_names(tasks.ingest) == []
    assert _pre_names(tasks.qc) == ["ingest"]
    assert _pre_names(tasks.opus) == ["ingest"]
    assert _pre_names(tasks.horizons) == ["ingest"]
    assert _pre_names(tasks.normalize) == ["ingest", "qc"]
    assert _pre_names(tasks.cog) == ["ingest", "qc"]
    assert _pre_names(tasks.export) == ["normalize"]


def test_run_all_order() -> None:
    assert _pre_names(tasks.run_all) == [
        "opus",
        "horizons",
        "normalize",
        "cog",
    ]


def test_notebook_dependencies_are_declared() -> None:
    assert _pre_names(tasks.notebook_ingest) == ["ingest"]
    assert _pre_names(tasks.notebook_qc) == ["qc"]
    assert _pre_names(tasks.notebook_opus) == ["opus"]
    assert _pre_names(tasks.notebook_horizons) == ["horizons"]
    assert _pre_names(tasks.notebook_normalize) == ["normalize"]
    assert _pre_names(tasks.notebook_cog) == ["cog"]


def test_invalid_dirty_stage_does_not_create_database(
    isolated_paths: Path,
) -> None:
    with pytest.raises(ValueError, match="unknown stage"):
        tasks.mark_dirty.body(None, "invalid")
    assert not Path(config.DB_PATH).exists()
