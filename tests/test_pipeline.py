"""Tests for serial pipeline orchestration and dirty-state control."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field

import pytest

from voyager_flyby.db import list_completed_product_ids, mark_complete, transaction
from voyager_flyby.pipeline import (
    STAGE_DEPENDENCIES,
    BaseStage,
    Pipeline,
    PipelineError,
    StageStatus,
    validate_dependency_graph,
)


@dataclass
class FakeStage(BaseStage):
    name: str
    inputs: tuple[str, ...]
    events: list[tuple[str, str]]
    artifacts: set[str] | None = None
    depends_on: tuple[str, ...] = field(init=False)
    stage_scoped: bool = field(init=False)

    def __post_init__(self) -> None:
        self.depends_on = STAGE_DEPENDENCIES[self.name]
        self.stage_scoped = self.name == "horizons"

    def input_product_ids(self, connection: sqlite3.Connection) -> tuple[str, ...]:
        return self.inputs

    def artifact_is_present(
        self, connection: sqlite3.Connection, product_id: str
    ) -> bool:
        return self.artifacts is None or product_id in self.artifacts

    def process(
        self, connection: sqlite3.Connection, product_ids: tuple[str, ...]
    ) -> None:
        with transaction(connection):
            for product_id in product_ids:
                self.events.append((self.name, product_id))
                mark_complete(connection, self.name, product_id)
                if self.artifacts is not None:
                    self.artifacts.add(product_id)


def make_pipeline(
    *, inputs: tuple[str, ...] = ("A", "B")
) -> tuple[Pipeline, dict[str, FakeStage], list[tuple[str, str]]]:
    events: list[tuple[str, str]] = []
    stages = {name: FakeStage(name, inputs, events) for name in STAGE_DEPENDENCIES}
    return Pipeline(stages.values()), stages, events


def seed_all_state(connection: sqlite3.Connection) -> None:
    with transaction(connection):
        for stage_name in STAGE_DEPENDENCIES:
            product_ids = ("",) if stage_name == "horizons" else ("A", "B")
            for product_id in product_ids:
                mark_complete(connection, stage_name, product_id)


def test_first_run_is_serial_and_second_run_is_no_op(
    db_connection: sqlite3.Connection,
) -> None:
    pipeline, _, events = make_pipeline()

    first = pipeline.run(db_connection, "normalize")

    assert events == [
        ("ingest", "A"),
        ("ingest", "B"),
        ("qc", "A"),
        ("qc", "B"),
        ("normalize", "A"),
        ("normalize", "B"),
    ]
    assert [result.stage for result in first] == ["ingest", "qc", "normalize"]
    assert all(result.processed_product_ids == ("A", "B") for result in first)

    events.clear()
    second = pipeline.run(db_connection, "normalize")

    assert events == []
    assert all(result.processed_product_ids == () for result in second)


def test_selective_and_all_product_dirtying(
    db_connection: sqlite3.Connection,
) -> None:
    pipeline, _, events = make_pipeline()
    pipeline.run(db_connection, "qc")
    events.clear()

    result = pipeline.mark_dirty(db_connection, "qc", product_id="A")
    assert result.deleted_by_stage == (("qc", 1),)
    pipeline.run(db_connection, "qc")
    assert events == [("qc", "A")]

    events.clear()
    result = pipeline.mark_dirty(db_connection, "qc")
    assert result.deleted_by_stage == (("qc", 2),)
    pipeline.run(db_connection, "qc")
    assert events == [("qc", "A"), ("qc", "B")]


def test_cascade_is_transitive_and_excludes_non_dependents(
    db_connection: sqlite3.Connection,
) -> None:
    pipeline, _, _ = make_pipeline()
    seed_all_state(db_connection)

    result = pipeline.mark_dirty(db_connection, "qc", product_id="A", cascade=True)

    assert result.deleted_by_stage == (("qc", 1), ("normalize", 1), ("cog", 1))
    assert list_completed_product_ids(db_connection, "ingest") == ["A", "B"]
    assert list_completed_product_ids(db_connection, "opus") == ["A", "B"]
    assert list_completed_product_ids(db_connection, "horizons") == [""]
    assert list_completed_product_ids(db_connection, "qc") == ["B"]
    assert result.total_deleted == 3


def test_all_product_cascade_uses_deterministic_stage_order(
    db_connection: sqlite3.Connection,
) -> None:
    pipeline, _, _ = make_pipeline()
    seed_all_state(db_connection)

    result = pipeline.mark_dirty(db_connection, "ingest", cascade=True)

    assert result.deleted_by_stage == (
        ("ingest", 2),
        ("qc", 2),
        ("opus", 2),
        ("horizons", 1),
        ("normalize", 2),
        ("cog", 2),
    )


def test_product_cascade_clears_stage_scoped_dependent(
    db_connection: sqlite3.Connection,
) -> None:
    pipeline, _, _ = make_pipeline()
    seed_all_state(db_connection)

    result = pipeline.mark_dirty(db_connection, "ingest", product_id="A", cascade=True)

    assert result.deleted_by_stage == (
        ("ingest", 1),
        ("qc", 1),
        ("opus", 1),
        ("horizons", 1),
        ("normalize", 1),
        ("cog", 1),
    )
    assert list_completed_product_ids(db_connection, "horizons") == []


def test_artifact_loss_overrides_completion_state(
    db_connection: sqlite3.Connection,
) -> None:
    pipeline, stages, events = make_pipeline(inputs=("A",))
    ingest = stages["ingest"]
    ingest.artifacts = {"A"}
    pipeline.run(db_connection, "ingest")
    events.clear()
    ingest.artifacts.clear()

    assert pipeline.status(db_connection, "ingest") == (
        StageStatus("ingest", done=0, pending=1, total=1, missing_artifacts=("A",)),
    )

    result = pipeline.run(db_connection, "ingest")
    assert result[0].processed_product_ids == ("A",)
    assert events == [("ingest", "A")]


def test_status_counts_current_inputs_and_stage_scoped_unit(
    db_connection: sqlite3.Connection,
) -> None:
    pipeline, _, _ = make_pipeline()
    with transaction(db_connection):
        mark_complete(db_connection, "ingest", "A")
        mark_complete(db_connection, "ingest", "STALE")
        mark_complete(db_connection, "horizons", "")

    statuses = {status.stage: status for status in pipeline.status(db_connection)}

    assert statuses["ingest"] == StageStatus("ingest", 1, 1, 2)
    assert statuses["qc"] == StageStatus("qc", 0, 2, 2)
    assert statuses["horizons"] == StageStatus("horizons", 1, 0, 1)


def test_run_deduplicates_shared_dependencies_and_keeps_declared_order(
    db_connection: sqlite3.Connection,
) -> None:
    pipeline, _, events = make_pipeline(inputs=("A",))

    results = pipeline.run(db_connection, "cog")

    assert [result.stage for result in results] == ["ingest", "qc", "cog"]
    assert events == [("ingest", "A"), ("qc", "A"), ("cog", "A")]


@pytest.mark.parametrize("operation", ["run", "status", "mark_dirty"])
def test_unknown_stage_is_rejected(
    db_connection: sqlite3.Connection, operation: str
) -> None:
    pipeline, _, _ = make_pipeline()

    with pytest.raises(PipelineError, match="unknown stage"):
        getattr(pipeline, operation)(db_connection, "missing")


def test_stage_scoped_horizons_rejects_product_dirty(
    db_connection: sqlite3.Connection,
) -> None:
    pipeline, _, _ = make_pipeline()

    with pytest.raises(PipelineError, match="does not accept a product ID"):
        pipeline.mark_dirty(db_connection, "horizons", product_id="A")


def test_dependency_graph_rejects_unknown_and_cycles() -> None:
    with pytest.raises(PipelineError, match="unknown dependencies"):
        validate_dependency_graph({"a": ("missing",)})
    with pytest.raises(PipelineError, match="cycle"):
        validate_dependency_graph({"a": ("b",), "b": ("a",)})


def test_pipeline_rejects_mismatched_or_missing_dependencies() -> None:
    events: list[tuple[str, str]] = []
    qc = FakeStage("qc", ("A",), events)
    with pytest.raises(PipelineError, match="unregistered dependencies"):
        Pipeline([qc])

    ingest = FakeStage("ingest", ("A",), events)
    ingest.depends_on = ("qc",)
    with pytest.raises(PipelineError, match="dependencies must be"):
        Pipeline([ingest])


def test_per_product_stage_rejects_empty_input_id(
    db_connection: sqlite3.Connection,
) -> None:
    pipeline, _, _ = make_pipeline(inputs=("",))

    with pytest.raises(PipelineError, match="empty product ID"):
        pipeline.status(db_connection, "ingest")
