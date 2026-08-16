from invoke import Collection

import tasks


def test_invoke_collection_exposes_required_tasks() -> None:
    names = set(Collection.from_module(tasks).task_names)

    assert {
        "ingest",
        "qc",
        "opus",
        "horizons",
        "normalize",
        "cog",
        "run-all",
        "export",
        "mark-dirty",
        "status",
        "notebook-ingest",
        "notebook-qc",
        "notebook-opus",
        "notebook-horizons",
        "notebook-normalize",
        "notebook-cog",
    }.issubset(names)
