from __future__ import annotations

from invoke import Collection

import tasks


def test_all_required_invoke_tasks_are_registered():
    collection = Collection.from_module(tasks)
    assert set(collection.task_names) == {
        "ingest",
        "qc",
        "opus",
        "horizons",
        "normalize",
        "cog",
        "run-all",
        "mark-dirty",
        "status",
        "export",
        "notebook-ingest",
        "notebook-qc",
        "notebook-opus",
        "notebook-horizons",
        "notebook-normalize",
        "notebook-cog",
    }


def test_stage_tasks_declare_dependencies():
    assert [dependency.name for dependency in tasks.qc.pre] == ["ingest"]
    assert [dependency.name for dependency in tasks.opus.pre] == ["ingest"]
    assert [dependency.name for dependency in tasks.horizons.pre] == ["ingest"]
    assert [dependency.name for dependency in tasks.normalize.pre] == [
        "ingest",
        "qc",
    ]
    assert [dependency.name for dependency in tasks.cog.pre] == ["ingest", "qc"]
    assert [dependency.name for dependency in tasks.export_task.pre] == ["normalize"]


def test_run_all_includes_every_branch():
    assert [dependency.name for dependency in tasks.run_all.pre] == [
        "opus",
        "horizons",
        "normalize",
        "cog",
    ]
