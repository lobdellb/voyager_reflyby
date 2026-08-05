"""Fixed stage graph and resumable pipeline-state mechanics."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, NamedTuple

from voyager_flyby import db

StageScope = Literal["product", "singleton"]
ArtifactCheck = Callable[[str], bool]
ProductProcessor = Callable[[sqlite3.Connection, str], None]
StageRunner = Callable[[], object]


@dataclass(frozen=True)
class Stage:
    """Declarative metadata for one fixed pipeline stage."""

    name: str
    depends_on: tuple[str, ...] = ()
    scope: StageScope = "product"

    @property
    def is_singleton(self) -> bool:
        return self.scope == "singleton"


STAGES: dict[str, Stage] = {
    "ingest": Stage("ingest"),
    "qc": Stage("qc", ("ingest",)),
    "opus": Stage("opus", ("ingest",)),
    "horizons": Stage("horizons", ("ingest",), "singleton"),
    "normalize": Stage("normalize", ("ingest", "qc")),
    "cog": Stage("cog", ("ingest", "qc")),
}


class DirtyMarker(NamedTuple):
    """One completion marker removed by :func:`mark_dirty`."""

    stage: str
    product_id: str


@dataclass(frozen=True)
class StageStatus:
    """Eligibility-based completion counts for one stage."""

    stage: str
    scope: StageScope
    done: int
    pending: int

    @property
    def total(self) -> int:
        return self.done + self.pending


def get_stage(stage: str) -> Stage:
    """Return fixed metadata for ``stage`` or reject an unknown name."""
    try:
        return STAGES[stage]
    except KeyError as exc:
        choices = ", ".join(STAGES)
        message = f"unknown pipeline stage {stage!r}; choose from: {choices}"
        raise ValueError(message) from exc


def topological_order(targets: str | Iterable[str] | None = None) -> tuple[str, ...]:
    """Return deterministic dependency-first order for the requested targets."""
    if targets is None:
        requested = tuple(STAGES)
    elif isinstance(targets, str):
        requested = (targets,)
    else:
        requested = tuple(targets)

    visited: set[str] = set()
    active: set[str] = set()
    ordered: list[str] = []

    def visit(name: str) -> None:
        stage = get_stage(name)
        if name in visited:
            return
        if name in active:
            raise RuntimeError(f"cycle in pipeline graph at {name!r}")
        active.add(name)
        for dependency in stage.depends_on:
            visit(dependency)
        active.remove(name)
        visited.add(name)
        ordered.append(name)

    for target in requested:
        visit(target)
    return tuple(ordered)


def run_dependencies(stage: str, runners: Mapping[str, StageRunner]) -> tuple[str, ...]:
    """Run a target and all its dependencies serially in deterministic order."""
    order = topological_order(stage)
    for name in order:
        try:
            runner = runners[name]
        except KeyError as exc:
            raise ValueError(f"no runner supplied for pipeline stage {name!r}") from exc
        runner()
    return order


def transitive_dependents(stage: str) -> tuple[str, ...]:
    """Return every direct or indirect dependent in registry order."""
    get_stage(stage)
    discovered: set[str] = set()

    def depends_on(candidate: str, dependency: str) -> bool:
        direct = STAGES[candidate].depends_on
        return dependency in direct or any(
            depends_on(parent, dependency) for parent in direct
        )

    for candidate in STAGES:
        if candidate != stage and depends_on(candidate, stage):
            discovered.add(candidate)
    return tuple(name for name in STAGES if name in discovered)


def _eligible_keys(
    stage: Stage, eligible_product_ids: Iterable[str] | None
) -> tuple[str, ...]:
    if stage.is_singleton:
        if eligible_product_ids is not None:
            supplied = set(eligible_product_ids)
            if supplied not in (set(), {""}):
                raise ValueError(f"stage {stage.name!r} uses one stage-scoped marker")
        return ("",)
    if eligible_product_ids is None:
        raise ValueError(f"eligible product IDs are required for stage {stage.name!r}")
    keys = set(eligible_product_ids)
    if "" in keys:
        raise ValueError("empty product_id is reserved for stage-scoped state")
    return tuple(sorted(keys))


def pending_inputs(
    connection: sqlite3.Connection,
    stage: str,
    eligible_product_ids: Iterable[str] | None = None,
    *,
    artifact_exists: ArtifactCheck | None = None,
) -> tuple[str, ...]:
    """Return deterministic eligible inputs that need processing.

    A missing required artifact overrides a recorded completion marker. Artifact
    checks receive the product ID, or ``""`` for the singleton Horizons stage.
    """
    metadata = get_stage(stage)
    eligible = _eligible_keys(metadata, eligible_product_ids)
    completed = db.completed_product_ids(connection, stage)
    return tuple(
        product_id
        for product_id in eligible
        if product_id not in completed
        or (artifact_exists is not None and not artifact_exists(product_id))
    )


def run_pending(
    connection: sqlite3.Connection,
    stage: str,
    eligible_product_ids: Iterable[str] | None,
    process: ProductProcessor,
    *,
    artifact_exists: ArtifactCheck | None = None,
) -> tuple[str, ...]:
    """Process pending inputs serially and transactionally mark each complete."""
    pending = pending_inputs(
        connection,
        stage,
        eligible_product_ids,
        artifact_exists=artifact_exists,
    )
    for product_id in pending:
        with connection:
            process(connection, product_id)
            db.record_completion(connection, stage, product_id)
    return pending


def status_for_stage(
    connection: sqlite3.Connection,
    stage: str,
    eligible_product_ids: Iterable[str] | None = None,
    *,
    artifact_exists: ArtifactCheck | None = None,
) -> StageStatus:
    """Calculate eligibility-aware done and pending counts for one stage."""
    metadata = get_stage(stage)
    eligible = _eligible_keys(metadata, eligible_product_ids)
    pending = pending_inputs(
        connection,
        stage,
        eligible,
        artifact_exists=artifact_exists,
    )
    return StageStatus(
        stage=stage,
        scope=metadata.scope,
        done=len(eligible) - len(pending),
        pending=len(pending),
    )


def pipeline_status(
    connection: sqlite3.Connection,
    eligible_by_stage: Mapping[str, Iterable[str] | None],
    *,
    artifact_checks: Mapping[str, ArtifactCheck] | None = None,
) -> tuple[StageStatus, ...]:
    """Calculate status for all six stages in fixed registry order."""
    unknown = set(eligible_by_stage).difference(STAGES)
    if unknown:
        message = f"unknown pipeline stages in eligibility map: {sorted(unknown)}"
        raise ValueError(message)
    missing = set(STAGES).difference(eligible_by_stage)
    if missing:
        raise ValueError(f"missing pipeline stage eligibility: {sorted(missing)}")
    checks = artifact_checks or {}
    return tuple(
        status_for_stage(
            connection,
            stage,
            eligible_by_stage[stage],
            artifact_exists=checks.get(stage),
        )
        for stage in STAGES
    )


def mark_dirty(
    stage: str,
    product_id: str | None = None,
    cascade: bool = False,
    *,
    connection: sqlite3.Connection | None = None,
    db_path: str | Path | None = None,
) -> tuple[DirtyMarker, ...]:
    """Remove completion markers for a stage and optionally its descendants.

    Dirtying never deletes output rows or cached files. A product-specific
    cascade carries that product through product-scoped descendants and removes
    ``""`` from singleton descendants.
    """
    metadata = get_stage(stage)
    if metadata.is_singleton and product_id is not None:
        raise ValueError(f"stage {stage!r} is stage-scoped and rejects --product")
    if product_id == "":
        raise ValueError("empty product_id is reserved for stage-scoped state")

    owns_connection = connection is None
    if connection is None:
        connection = db.connect(db_path)
    affected_stages = (stage, *transitive_dependents(stage)) if cascade else (stage,)
    removed: list[DirtyMarker] = []
    try:
        with connection:
            for affected_stage in affected_stages:
                affected = STAGES[affected_stage]
                key = None
                if product_id is not None:
                    key = "" if affected.is_singleton else product_id
                removed.extend(
                    DirtyMarker(affected_stage, removed_product)
                    for removed_product in db.delete_completion(
                        connection, affected_stage, key
                    )
                )
        return tuple(removed)
    finally:
        if owns_connection:
            connection.close()
