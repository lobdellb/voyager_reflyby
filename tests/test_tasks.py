from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from invoke import Collection, Executor
from invoke.exceptions import Exit

from voyager_flyby import config, db
from voyager_flyby.stages import ingest

TASKS_PATH = Path(__file__).parents[1] / "tasks.py"
TASKS_SPEC = importlib.util.spec_from_file_location("voyager_invoke_tasks", TASKS_PATH)
assert TASKS_SPEC is not None and TASKS_SPEC.loader is not None
tasks = importlib.util.module_from_spec(TASKS_SPEC)
TASKS_SPEC.loader.exec_module(tasks)

EXPECTED_TASKS = {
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
}


def _pre_names(task) -> tuple[str, ...]:
    return tuple(prerequisite.name for prerequisite in task.pre)


def _execute(task_name: str, **kwargs) -> None:
    namespace = Collection.from_module(tasks)
    Executor(namespace).execute((task_name, kwargs))


def test_task_collection_and_declared_dependencies_are_exact() -> None:
    namespace = Collection.from_module(tasks)
    assert set(namespace.task_names) == EXPECTED_TASKS
    assert _pre_names(tasks.ingest) == ()
    assert _pre_names(tasks.qc) == ("ingest",)
    assert _pre_names(tasks.opus) == ("ingest",)
    assert _pre_names(tasks.horizons) == ("ingest",)
    assert _pre_names(tasks.normalize) == ("ingest", "qc")
    assert _pre_names(tasks.cog) == ("ingest", "qc")
    assert _pre_names(tasks.run_all) == (
        "qc",
        "opus",
        "horizons",
        "normalize",
        "cog",
    )
    assert _pre_names(tasks.export) == ("normalize",)
    assert {
        task_name: _pre_names(namespace[task_name])
        for task_name in (
            "notebook-ingest",
            "notebook-qc",
            "notebook-opus",
            "notebook-horizons",
            "notebook-normalize",
            "notebook-cog",
        )
    } == {
        "notebook-ingest": ("ingest",),
        "notebook-qc": ("qc",),
        "notebook-opus": ("opus",),
        "notebook-horizons": ("horizons",),
        "notebook-normalize": ("normalize",),
        "notebook-cog": ("cog",),
    }


def test_run_all_is_serial_covers_every_branch_and_deduplicates(
    monkeypatch,
) -> None:
    calls: list[str] = []

    def component(module_name, callable_name="run"):
        assert callable_name == "run"
        stage = module_name.rsplit(".", 1)[-1]
        return lambda: calls.append(stage)

    monkeypatch.setattr(tasks, "_component_callable", component)
    _execute("run-all")

    assert calls == ["ingest", "qc", "opus", "horizons", "normalize", "cog"]


def test_export_runs_only_its_real_tracked_prerequisites(monkeypatch) -> None:
    calls: list[tuple[str, dict[str, object]]] = []

    def component(module_name, callable_name="run"):
        assert callable_name == "run"
        component_name = module_name.rsplit(".", 1)[-1]

        def run(**kwargs):
            calls.append((component_name, kwargs))

        return run

    monkeypatch.setattr(tasks, "_component_callable", component)
    _execute("export", name="basic", annotate=True)

    assert calls == [
        ("ingest", {}),
        ("qc", {}),
        ("normalize", {}),
        ("export", {"name": "basic", "annotate": True}),
    ]


def test_export_rejects_ad_hoc_recipe_names_before_dispatch(monkeypatch) -> None:
    dispatched = False

    def component(_module_name, _callable_name="run"):
        nonlocal dispatched
        dispatched = True
        return lambda **_kwargs: None

    monkeypatch.setattr(tasks, "_component_callable", component)
    with pytest.raises(Exit, match="available recipes: basic"):
        tasks.export.body(None, name="partial", annotate=False)
    assert not dispatched


def _seed_markers(database: Path) -> None:
    connection = db.connect(database)
    try:
        with connection:
            for stage in ("ingest", "qc", "opus", "normalize", "cog"):
                db.record_completion(connection, stage, "A")
            db.record_completion(connection, "horizons", "")
    finally:
        connection.close()


def test_mark_dirty_prints_exact_removed_markers_and_cascade_scope(
    tmp_path, monkeypatch, capsys
) -> None:
    database = tmp_path / "pipeline.sqlite"
    _seed_markers(database)
    monkeypatch.setattr(config, "DB_PATH", database)

    tasks.mark_dirty.body(None, "ingest", product="A", cascade=True)

    assert capsys.readouterr().out.splitlines() == [
        "cascade descendants: qc, opus, horizons, normalize, cog",
        "removed markers: 6",
        "removed stage=ingest product=A",
        "removed stage=qc product=A",
        "removed stage=opus product=A",
        "removed stage=horizons product=<stage-scoped>",
        "removed stage=normalize product=A",
        "removed stage=cog product=A",
    ]


def test_mark_dirty_reports_no_matching_marker(tmp_path, monkeypatch, capsys) -> None:
    database = tmp_path / "pipeline.sqlite"
    db.connect(database).close()
    monkeypatch.setattr(config, "DB_PATH", database)

    tasks.mark_dirty.body(None, "qc", product="missing", cascade=False)

    assert capsys.readouterr().out == "removed markers: 0\n"


@pytest.mark.parametrize(
    ("stage", "product", "message"),
    [
        ("unknown", None, "unknown pipeline stage"),
        ("horizons", "A", "stage-scoped and rejects --product"),
        ("qc", "", "empty product_id is reserved"),
    ],
)
def test_mark_dirty_turns_argument_errors_into_cli_exits(
    stage, product, message
) -> None:
    with pytest.raises(Exit, match=message):
        tasks.mark_dirty.body(None, stage, product=product, cascade=False)


def _insert_metadata(connection, product_id: str, *, is_used: int) -> None:
    connection.execute(
        """
        INSERT INTO image_metadata (
            product_id, instrument_name, pvl_json, is_used
        ) VALUES (?, 'camera', '{}', ?)
        """,
        (product_id, is_used),
    )


def test_status_uses_eligibility_artifacts_and_singleton_scope(
    tmp_path, monkeypatch, capsys
) -> None:
    database = tmp_path / "pipeline.sqlite"
    images_dir = tmp_path / "images"
    external_dir = tmp_path / "external"
    images_dir.mkdir()
    (external_dir / "opus").mkdir(parents=True)
    (external_dir / "horizons").mkdir(parents=True)
    monkeypatch.setattr(config, "DB_PATH", database)
    monkeypatch.setattr(config, "IMAGES_DIR", images_dir)
    monkeypatch.setattr(config, "EXTERNAL_DIR", external_dir)

    connection = db.connect(database)
    try:
        ingest.setup_schema(connection)
        with connection:
            _insert_metadata(connection, "A", is_used=1)
            _insert_metadata(connection, "B", is_used=0)
            for stage, product_id in (
                ("ingest", "A"),
                ("ingest", "B"),
                ("qc", "A"),
                ("opus", "A"),
                ("opus", "B"),
                ("horizons", ""),
                ("normalize", "A"),
            ):
                db.record_completion(connection, stage, product_id)
        (images_dir / "A.pkl").touch()
        (external_dir / "opus" / "A.json").touch()
        (external_dir / "horizons" / "state.txt").touch()
    finally:
        connection.close()

    tasks.status.body(None)

    assert capsys.readouterr().out.splitlines() == [
        "ingest: scope=product done=1 pending=1 total=2",
        "qc: scope=product done=1 pending=1 total=2",
        "opus: scope=product done=1 pending=1 total=2",
        "horizons: scope=singleton (product_id='') done=1 pending=0 total=1",
        "normalize: scope=product done=1 pending=0 total=1",
        "cog: scope=product done=0 pending=1 total=1",
    ]


@pytest.mark.parametrize(
    "notebook_name",
    ("ingest", "qc", "opus", "horizons", "normalize", "cog"),
)
def test_notebook_command_uses_argument_list_and_check(
    notebook_name, monkeypatch
) -> None:
    calls: list[tuple[list[str], bool]] = []

    def component(module_name, callable_name="run"):
        assert (module_name, callable_name) == ("subprocess", "run")

        def run(command, *, check):
            calls.append((command, check))

        return run

    monkeypatch.setattr(tasks, "_component_callable", component)
    tasks._launch_notebook(notebook_name)

    assert calls == [
        (
            [
                "uv",
                "run",
                "marimo",
                "edit",
                f"src/analysis/notebook_{notebook_name}.py",
            ],
            True,
        )
    ]


def test_notebook_task_runs_corresponding_stage_first(monkeypatch) -> None:
    calls: list[str] = []

    def component(module_name, callable_name="run"):
        if module_name == "subprocess":
            return lambda _command, *, check: calls.append(f"notebook:{check}")
        stage = module_name.rsplit(".", 1)[-1]
        return lambda: calls.append(stage)

    monkeypatch.setattr(tasks, "_component_callable", component)
    _execute("notebook-qc")

    assert calls == ["ingest", "qc", "notebook:True"]
