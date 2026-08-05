"""Serial stage orchestration, status reporting, and dirty-state control."""

from __future__ import annotations

import sqlite3
from abc import ABC, abstractmethod
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType

from voyager_flyby.db import (
    delete_completion_rows,
    list_completed_product_ids,
    transaction,
)

STAGE_DEPENDENCIES: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "ingest": (),
        "qc": ("ingest",),
        "opus": ("ingest",),
        "horizons": ("ingest",),
        "normalize": ("ingest", "qc"),
        "cog": ("ingest", "qc"),
    }
)
STAGE_ORDER = tuple(STAGE_DEPENDENCIES)
STAGE_SCOPED = frozenset({"horizons"})


class PipelineError(ValueError):
    """Raised when a stage name or dependency graph is invalid."""


@dataclass(frozen=True, slots=True)
class StageStatus:
    """Completion status for a stage's current input set."""

    stage: str
    done: int
    pending: int
    total: int
    missing_artifacts: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class StageRun:
    """The work requested from one stage during a pipeline run."""

    stage: str
    processed_product_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class DirtyResult:
    """State rows removed by one dirty operation, in deterministic order."""

    deleted_by_stage: tuple[tuple[str, int], ...]

    @property
    def total_deleted(self) -> int:
        """Return the total number of removed state rows."""
        return sum(count for _, count in self.deleted_by_stage)


class BaseStage(ABC):
    """Small interface implemented by every tracked pipeline stage.

    A concrete stage owns its schema and transaction boundaries. In particular,
    :meth:`process` must write output and completion rows atomically; the
    orchestration layer never marks work complete on a stage's behalf.
    """

    name: str
    depends_on: tuple[str, ...] = ()
    stage_scoped = False

    def setup(self, connection: sqlite3.Connection) -> None:
        """Create this stage's output schema when needed."""
        return None

    def input_product_ids(self, connection: sqlite3.Connection) -> Iterable[str]:
        """Return the stage's current per-product input set."""
        if self.stage_scoped:
            return ("",)
        raise NotImplementedError

    def artifact_is_present(
        self, connection: sqlite3.Connection, product_id: str
    ) -> bool:
        """Return whether required disk output exists for nominally done work."""
        return True

    @abstractmethod
    def process(
        self, connection: sqlite3.Connection, product_ids: Sequence[str]
    ) -> None:
        """Process pending IDs serially and transactionally mark each complete."""

    def current_product_ids(self, connection: sqlite3.Connection) -> tuple[str, ...]:
        """Return a validated, deterministic snapshot of the current input set."""
        if self.stage_scoped:
            return ("",)
        product_ids = tuple(sorted(set(self.input_product_ids(connection))))
        if any(not product_id for product_id in product_ids):
            raise PipelineError(
                f"per-product stage {self.name!r} returned an empty product ID"
            )
        return product_ids

    def pending_product_ids(self, connection: sqlite3.Connection) -> tuple[str, ...]:
        """Return state-pending or artifact-invalidated input IDs."""
        completed = set(list_completed_product_ids(connection, self.name))
        return tuple(
            product_id
            for product_id in self.current_product_ids(connection)
            if product_id not in completed
            or not self.artifact_is_present(connection, product_id)
        )

    def status(self, connection: sqlite3.Connection) -> StageStatus:
        """Report done/pending counts, including missing required artifacts."""
        product_ids = self.current_product_ids(connection)
        completed = set(list_completed_product_ids(connection, self.name))
        missing_artifacts = tuple(
            product_id
            for product_id in product_ids
            if product_id in completed
            and not self.artifact_is_present(connection, product_id)
        )
        pending = sum(
            product_id not in completed or product_id in missing_artifacts
            for product_id in product_ids
        )
        return StageStatus(
            stage=self.name,
            done=len(product_ids) - pending,
            pending=pending,
            total=len(product_ids),
            missing_artifacts=missing_artifacts,
        )


class Pipeline:
    """A collection of fixed pipeline stages executed in dependency order."""

    def __init__(self, stages: Iterable[BaseStage]) -> None:
        by_name: dict[str, BaseStage] = {}
        for stage in stages:
            if stage.name in by_name:
                raise PipelineError(f"duplicate stage: {stage.name!r}")
            _validate_stage_name(stage.name)
            expected_dependencies = STAGE_DEPENDENCIES[stage.name]
            if tuple(stage.depends_on) != expected_dependencies:
                raise PipelineError(
                    f"stage {stage.name!r} dependencies must be "
                    f"{expected_dependencies!r}, got {tuple(stage.depends_on)!r}"
                )
            expected_scope = stage.name in STAGE_SCOPED
            if stage.stage_scoped != expected_scope:
                raise PipelineError(
                    f"stage {stage.name!r} stage_scoped must be {expected_scope}"
                )
            by_name[stage.name] = stage

        for name, stage in by_name.items():
            missing = [
                dependency
                for dependency in stage.depends_on
                if dependency not in by_name
            ]
            if missing:
                raise PipelineError(
                    f"stage {name!r} has unregistered dependencies: {missing!r}"
                )
        self._stages = by_name

    def run(
        self, connection: sqlite3.Connection, stage_name: str
    ) -> tuple[StageRun, ...]:
        """Run a stage and its dependencies once each, strictly serially."""
        stage = self._registered_stage(stage_name)
        completed: set[str] = set()
        results: list[StageRun] = []

        def run_one(current: BaseStage) -> None:
            if current.name in completed:
                return
            for dependency_name in current.depends_on:
                run_one(self._registered_stage(dependency_name))
            current.setup(connection)
            pending = current.pending_product_ids(connection)
            if pending:
                current.process(connection, pending)
            results.append(StageRun(current.name, pending))
            completed.add(current.name)

        run_one(stage)
        return tuple(results)

    def status(
        self, connection: sqlite3.Connection, stage_name: str | None = None
    ) -> tuple[StageStatus, ...]:
        """Return status for one stage or every registered stage."""
        if stage_name is not None:
            stages = (self._registered_stage(stage_name),)
        else:
            stages = tuple(
                self._stages[name] for name in STAGE_ORDER if name in self._stages
            )
        statuses: list[StageStatus] = []
        for stage in stages:
            stage.setup(connection)
            statuses.append(stage.status(connection))
        return tuple(statuses)

    def mark_dirty(
        self,
        connection: sqlite3.Connection,
        stage_name: str,
        *,
        product_id: str | None = None,
        cascade: bool = False,
    ) -> DirtyResult:
        """Delete completion rows for one stage and optional dependents."""
        self._registered_stage(stage_name)
        if stage_name in STAGE_SCOPED and product_id is not None:
            raise PipelineError(
                f"stage-scoped stage {stage_name!r} does not accept a product ID"
            )

        affected = _affected_stages(stage_name) if cascade else (stage_name,)
        deleted: list[tuple[str, int]] = []
        with transaction(connection):
            for affected_name in affected:
                target_product = product_id
                if product_id is not None and affected_name in STAGE_SCOPED:
                    target_product = ""
                count = delete_completion_rows(
                    connection, affected_name, target_product
                )
                deleted.append((affected_name, count))
        return DirtyResult(tuple(deleted))

    def _registered_stage(self, stage_name: str) -> BaseStage:
        _validate_stage_name(stage_name)
        try:
            return self._stages[stage_name]
        except KeyError as error:
            raise PipelineError(f"stage is not registered: {stage_name!r}") from error


def validate_dependency_graph(
    graph: Mapping[str, Iterable[str]],
) -> tuple[str, ...]:
    """Validate names/dependencies and return a deterministic topological order."""
    dependencies = {name: tuple(values) for name, values in graph.items()}
    for name, values in dependencies.items():
        unknown = sorted(set(values) - dependencies.keys())
        if unknown:
            raise PipelineError(f"stage {name!r} has unknown dependencies: {unknown!r}")

    temporary: set[str] = set()
    permanent: set[str] = set()
    order: list[str] = []

    def visit(name: str) -> None:
        if name in permanent:
            return
        if name in temporary:
            raise PipelineError(f"dependency cycle includes stage {name!r}")
        temporary.add(name)
        for dependency in sorted(dependencies[name]):
            visit(dependency)
        temporary.remove(name)
        permanent.add(name)
        order.append(name)

    for name in sorted(dependencies):
        visit(name)
    return tuple(order)


def _affected_stages(stage_name: str) -> tuple[str, ...]:
    affected = {stage_name}
    changed = True
    while changed:
        changed = False
        for candidate, dependencies in STAGE_DEPENDENCIES.items():
            if candidate not in affected and affected.intersection(dependencies):
                affected.add(candidate)
                changed = True
    return tuple(name for name in STAGE_ORDER if name in affected)


def _validate_stage_name(stage_name: str) -> None:
    if stage_name not in STAGE_DEPENDENCIES:
        raise PipelineError(f"unknown stage: {stage_name!r}")


validate_dependency_graph(STAGE_DEPENDENCIES)
