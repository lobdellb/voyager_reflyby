"""Tests for thin Invoke adapters and their operator-facing output."""

from __future__ import annotations

from dataclasses import dataclass, field
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import ModuleType

import pytest
from invoke import Collection
from invoke.executor import Executor

from voyager_flyby.export import ExportResult
from voyager_flyby.pipeline import DirtyResult, StageRun, StageStatus


def load_tasks_module() -> ModuleType:
    task_path = Path(__file__).parents[1] / "tasks.py"
    spec = spec_from_file_location("project_tasks", task_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load Invoke tasks from {task_path}")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


tasks = load_tasks_module()


@dataclass
class FakeConnection:
    closed: bool = False

    def close(self) -> None:
        self.closed = True


@dataclass
class FakeContext:
    run_calls: list[tuple[str, bool]] = field(default_factory=list)

    def run(self, command: str, *, pty: bool) -> None:
        self.run_calls.append((command, pty))


@dataclass
class FakePipeline:
    dirty_result: DirtyResult = field(default_factory=lambda: DirtyResult(()))
    run_result: tuple[StageRun, ...] = ()
    statuses: tuple[StageStatus, ...] = ()
    dirty_calls: list[tuple[object, str, str | None, bool]] = field(
        default_factory=list
    )
    status_calls: list[object] = field(default_factory=list)
    run_calls: list[tuple[object, str]] = field(default_factory=list)

    def mark_dirty(
        self,
        connection: object,
        stage: str,
        *,
        product_id: str | None,
        cascade: bool,
    ) -> DirtyResult:
        self.dirty_calls.append((connection, stage, product_id, cascade))
        return self.dirty_result

    def status(self, connection: object) -> tuple[StageStatus, ...]:
        self.status_calls.append(connection)
        return self.statuses

    def run(self, connection: object, stage: str) -> tuple[StageRun, ...]:
        self.run_calls.append((connection, stage))
        return self.run_result


def test_run_mark_dirty_forwards_arguments_and_prints_counts() -> None:
    connection = FakeConnection()
    pipeline = FakePipeline(
        dirty_result=DirtyResult((("ingest", 1), ("horizons", 1), ("qc", 0)))
    )
    lines: list[str] = []

    result = tasks.run_mark_dirty(
        pipeline,  # type: ignore[arg-type]
        connection,  # type: ignore[arg-type]
        "ingest",
        product="C123_GEOMED",
        cascade=True,
        output=lines.append,
    )

    assert result is pipeline.dirty_result
    assert pipeline.dirty_calls == [(connection, "ingest", "C123_GEOMED", True)]
    assert lines == [
        "ingest: deleted 1 completion row(s)",
        "horizons: deleted 1 completion row(s)",
        "qc: deleted 0 completion row(s)",
        "total deleted: 2",
    ]


@pytest.mark.parametrize(
    ("stage", "product", "message"),
    [
        ("", None, "stage must not be empty"),
        ("ingest", "  ", "product must not be empty"),
    ],
)
def test_run_mark_dirty_rejects_empty_arguments(
    stage: str, product: str | None, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        tasks.run_mark_dirty(
            FakePipeline(),  # type: ignore[arg-type]
            FakeConnection(),  # type: ignore[arg-type]
            stage,
            product=product,
        )


def test_run_status_prints_counts_and_missing_artifacts() -> None:
    connection = FakeConnection()
    statuses = (
        StageStatus("ingest", done=2, pending=1, total=3, missing_artifacts=("B",)),
        StageStatus("horizons", done=0, pending=1, total=1),
    )
    pipeline = FakePipeline(statuses=statuses)
    lines: list[str] = []

    result = tasks.run_status(
        pipeline,  # type: ignore[arg-type]
        connection,  # type: ignore[arg-type]
        output=lines.append,
    )

    assert result == statuses
    assert pipeline.status_calls == [connection]
    assert lines == [
        "stage done pending total missing_artifacts",
        "ingest 2 1 3 B",
        "horizons 0 1 1 -",
    ]


def test_run_ingest_runs_registered_stage_and_prints_count() -> None:
    connection = FakeConnection()
    runs = (StageRun("ingest", ("A", "B")),)
    pipeline = FakePipeline(run_result=runs)
    lines: list[str] = []

    result = tasks.run_ingest(
        pipeline,  # type: ignore[arg-type]
        connection,  # type: ignore[arg-type]
        output=lines.append,
    )

    assert result == runs
    assert pipeline.run_calls == [(connection, "ingest")]
    assert lines == ["ingest: processed 2 product(s)"]


def test_run_stage_runs_named_stage_and_reports_pipeline_dependencies() -> None:
    connection = FakeConnection()
    runs = (
        StageRun("ingest", ()),
        StageRun("qc", ("A", "B")),
    )
    pipeline = FakePipeline(run_result=runs)
    lines: list[str] = []

    result = tasks.run_stage(
        pipeline,  # type: ignore[arg-type]
        connection,  # type: ignore[arg-type]
        "qc",
        output=lines.append,
    )

    assert result == runs
    assert pipeline.run_calls == [(connection, "qc")]
    assert lines == [
        "ingest: processed 0 product(s)",
        "qc: processed 2 product(s)",
    ]


def test_run_export_forwards_recipe_options_and_prints_result(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    connection = FakeConnection()
    result = ExportResult(
        run_dir=tmp_path / "export_basic_20200101_000000",
        images_dir=tmp_path / "export_basic_20200101_000000/images",
        video_path=tmp_path / "export_basic_20200101_000000/video.mp4",
        frame_count=17,
    )
    calls: list[tuple[object, str, bool]] = []

    def fake_export_recipe(
        received_connection: object,
        name: str,
        *,
        annotate: bool,
    ) -> ExportResult:
        calls.append((received_connection, name, annotate))
        return result

    monkeypatch.setattr(tasks, "export_recipe", fake_export_recipe)
    lines: list[str] = []

    actual = tasks.run_export(
        connection,  # type: ignore[arg-type]
        name="basic",
        annotate=True,
        output=lines.append,
    )

    assert actual is result
    assert calls == [(connection, "basic", True)]
    assert lines == [f"export basic: wrote 17 frame(s) to {result.run_dir}"]


def test_run_notebook_launches_exact_path_with_pty() -> None:
    context = FakeContext()

    tasks.run_notebook(  # type: ignore[arg-type]
        context,
        "src/analysis/notebook_ingest.py",
    )

    assert context.run_calls == [
        ("uv run marimo edit src/analysis/notebook_ingest.py", True)
    ]


def test_mark_dirty_invoke_adapter_builds_pipeline_and_closes_connection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connection = FakeConnection()
    pipeline = FakePipeline(dirty_result=DirtyResult((("qc", 1),)))
    monkeypatch.setattr(tasks, "_build_pipeline", lambda: pipeline)
    monkeypatch.setattr(tasks, "connect", lambda: connection)
    lines: list[str] = []
    monkeypatch.setattr(tasks, "print", lines.append, raising=False)

    tasks.mark_dirty.body(
        None,
        "qc",
        product="A",
        cascade=True,
    )

    assert connection.closed
    assert pipeline.dirty_calls == [(connection, "qc", "A", True)]
    assert lines == ["qc: deleted 1 completion row(s)", "total deleted: 1"]


def test_status_invoke_adapter_builds_pipeline_and_closes_connection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connection = FakeConnection()
    pipeline = FakePipeline(statuses=(StageStatus("ingest", 0, 0, 0),))
    monkeypatch.setattr(tasks, "_build_pipeline", lambda: pipeline)
    monkeypatch.setattr(tasks, "connect", lambda: connection)
    lines: list[str] = []
    monkeypatch.setattr(tasks, "print", lines.append, raising=False)

    tasks.status.body(None)

    assert connection.closed
    assert pipeline.status_calls == [connection]
    assert lines == [
        "stage done pending total missing_artifacts",
        "ingest 0 0 0 -",
    ]


def test_ingest_invoke_adapter_builds_pipeline_and_closes_connection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connection = FakeConnection()
    pipeline = FakePipeline(run_result=(StageRun("ingest", ("A",)),))
    monkeypatch.setattr(tasks, "_build_pipeline", lambda: pipeline)
    monkeypatch.setattr(tasks, "connect", lambda: connection)
    lines: list[str] = []
    monkeypatch.setattr(tasks, "print", lines.append, raising=False)

    tasks.ingest.body(None)

    assert connection.closed
    assert pipeline.run_calls == [(connection, "ingest")]
    assert lines == ["ingest: processed 1 product(s)"]


@pytest.mark.parametrize(
    ("invoke_task", "stage"),
    [
        (tasks.qc, "qc"),
        (tasks.opus, "opus"),
        (tasks.horizons, "horizons"),
    ],
)
def test_stage_invoke_adapters_build_pipeline_run_stage_and_close_connection(
    monkeypatch: pytest.MonkeyPatch,
    invoke_task: object,
    stage: str,
) -> None:
    connection = FakeConnection()
    pipeline = FakePipeline(
        run_result=(StageRun("ingest", ()), StageRun(stage, ("A",)))
    )
    monkeypatch.setattr(tasks, "_build_pipeline", lambda: pipeline)
    monkeypatch.setattr(tasks, "connect", lambda: connection)
    lines: list[str] = []
    monkeypatch.setattr(tasks, "print", lines.append, raising=False)

    invoke_task.body(None)  # type: ignore[attr-defined]

    assert connection.closed
    assert pipeline.run_calls == [(connection, stage)]
    assert lines == [
        "ingest: processed 0 product(s)",
        f"{stage}: processed 1 product(s)",
    ]


def test_normalize_invoke_adapter_runs_stage_and_closes_connection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connection = FakeConnection()
    pipeline = FakePipeline(
        run_result=(
            StageRun("ingest", ()),
            StageRun("qc", ()),
            StageRun("normalize", ("A",)),
        )
    )
    monkeypatch.setattr(tasks, "_build_pipeline", lambda: pipeline)
    monkeypatch.setattr(tasks, "connect", lambda: connection)
    lines: list[str] = []
    monkeypatch.setattr(tasks, "print", lines.append, raising=False)

    tasks.normalize.body(None)

    assert connection.closed
    assert pipeline.run_calls == [(connection, "normalize")]
    assert lines == [
        "ingest: processed 0 product(s)",
        "qc: processed 0 product(s)",
        "normalize: processed 1 product(s)",
    ]


def test_cog_invoke_adapter_runs_stage_and_closes_connection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connection = FakeConnection()
    pipeline = FakePipeline(
        run_result=(
            StageRun("ingest", ()),
            StageRun("qc", ()),
            StageRun("cog", ("A",)),
        )
    )
    monkeypatch.setattr(tasks, "_build_pipeline", lambda: pipeline)
    monkeypatch.setattr(tasks, "connect", lambda: connection)
    lines: list[str] = []
    monkeypatch.setattr(tasks, "print", lines.append, raising=False)

    tasks.cog.body(None)

    assert connection.closed
    assert pipeline.run_calls == [(connection, "cog")]
    assert lines == [
        "ingest: processed 0 product(s)",
        "qc: processed 0 product(s)",
        "cog: processed 1 product(s)",
    ]


def test_export_invoke_adapter_forwards_options_and_closes_connection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connection = FakeConnection()
    calls: list[tuple[object, str, bool, object]] = []

    def fake_run_export(
        received_connection: object,
        *,
        name: str,
        annotate: bool,
        output: object,
    ) -> None:
        calls.append((received_connection, name, annotate, output))

    monkeypatch.setattr(tasks, "connect", lambda: connection)
    monkeypatch.setattr(tasks, "run_export", fake_run_export)
    lines: list[str] = []
    monkeypatch.setattr(tasks, "print", lines.append, raising=False)

    tasks.export.body(None, name="basic", annotate=True)

    assert connection.closed
    assert calls == [(connection, "basic", True, lines.append)]


def test_run_all_executes_each_stage_once_in_deterministic_serial_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pipeline = FakePipeline()
    connections: list[FakeConnection] = []

    def fake_connect() -> FakeConnection:
        connection = FakeConnection()
        connections.append(connection)
        return connection

    monkeypatch.setattr(tasks, "_build_pipeline", lambda: pipeline)
    monkeypatch.setattr(tasks, "connect", fake_connect)
    monkeypatch.setattr(tasks, "print", lambda _line: None, raising=False)
    namespace = Collection(
        tasks.ingest,
        tasks.qc,
        tasks.opus,
        tasks.horizons,
        tasks.normalize,
        tasks.cog,
        tasks.run_all,
    )

    Executor(namespace).execute("run-all")

    assert [stage for _connection, stage in pipeline.run_calls] == [
        "ingest",
        "qc",
        "opus",
        "horizons",
        "normalize",
        "cog",
    ]
    assert len(connections) == 6
    assert all(connection.closed for connection in connections)


@pytest.mark.parametrize(
    ("invoke_task", "notebook_path"),
    [
        (tasks.notebook_ingest, "src/analysis/notebook_ingest.py"),
        (tasks.notebook_qc, "src/analysis/notebook_qc.py"),
        (tasks.notebook_opus, "src/analysis/notebook_opus.py"),
        (tasks.notebook_horizons, "src/analysis/notebook_horizons.py"),
        (tasks.notebook_normalize, "src/analysis/notebook_normalize.py"),
        (tasks.notebook_cog, "src/analysis/notebook_cog.py"),
    ],
)
def test_notebook_invoke_adapters_launch_exact_marimo_paths(
    invoke_task: object,
    notebook_path: str,
) -> None:
    context = FakeContext()

    invoke_task.body(context)  # type: ignore[attr-defined]

    assert context.run_calls == [(f"uv run marimo edit {notebook_path}", True)]


def test_build_pipeline_has_clear_missing_registry_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from voyager_flyby import stages

    monkeypatch.delattr(stages, "build_pipeline", raising=False)
    with pytest.raises(RuntimeError, match="stage registry is not available"):
        tasks._build_pipeline()


def test_build_pipeline_delegates_to_lazy_stage_registry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from voyager_flyby import stages

    pipeline = FakePipeline()
    monkeypatch.setattr(stages, "build_pipeline", lambda: pipeline, raising=False)

    assert tasks._build_pipeline() is pipeline


def test_invoke_task_names_and_options() -> None:
    assert tasks.mark_dirty.name == "mark-dirty"
    assert tasks.mark_dirty.positional == ["stage"]
    assert tasks.status.name == "status"
    assert tasks.ingest.name == "ingest"
    assert tasks.ingest.pre == []
    assert tasks.qc.name == "qc"
    assert tasks.opus.name == "opus"
    assert tasks.horizons.name == "horizons"
    assert tasks.normalize.name == "normalize"
    assert tasks.cog.name == "cog"
    assert tasks.export.name == "export"
    assert tasks.run_all.name == "run-all"
    assert tasks.notebook_ingest.name == "notebook-ingest"
    assert tasks.notebook_qc.name == "notebook-qc"
    assert tasks.notebook_opus.name == "notebook-opus"
    assert tasks.notebook_horizons.name == "notebook-horizons"
    assert tasks.notebook_normalize.name == "notebook-normalize"
    assert tasks.notebook_cog.name == "notebook-cog"
    assert tasks.qc.pre == [tasks.ingest]
    assert tasks.opus.pre == [tasks.ingest]
    assert tasks.horizons.pre == [tasks.ingest]
    assert tasks.normalize.pre == [tasks.ingest, tasks.qc]
    assert tasks.cog.pre == [tasks.ingest, tasks.qc]
    assert tasks.export.pre == [tasks.ingest, tasks.qc, tasks.normalize]
    assert tasks.run_all.pre == [
        tasks.ingest,
        tasks.qc,
        tasks.opus,
        tasks.horizons,
        tasks.normalize,
        tasks.cog,
    ]
    assert tasks.notebook_ingest.pre == [tasks.ingest]
    assert tasks.notebook_qc.pre == [tasks.qc]
    assert tasks.notebook_opus.pre == [tasks.opus]
    assert tasks.notebook_horizons.pre == [tasks.horizons]
    assert tasks.notebook_normalize.pre == [tasks.normalize]
    assert tasks.notebook_cog.pre == [tasks.cog]
    assert {argument.name for argument in tasks.mark_dirty.get_arguments()} >= {
        "stage",
        "product",
        "cascade",
    }
    assert {argument.name for argument in tasks.export.get_arguments()} >= {
        "name",
        "annotate",
    }


def test_invoke_namespace_contains_every_build_command() -> None:
    namespace = Collection.from_module(tasks)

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
    } <= set(namespace.task_names)
