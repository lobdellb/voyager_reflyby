"""Stage registry, dependency traversal, dirtying, and status."""

from __future__ import annotations

import importlib
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

from voyager_flyby import db


@dataclass(frozen=True)
class StageDefinition:
    """Static metadata for one pipeline stage."""

    name: str
    dependencies: tuple[str, ...]
    module_name: str
    stage_scoped: bool = False


STAGES: dict[str, StageDefinition] = {
    "ingest": StageDefinition("ingest", (), "voyager_flyby.stages.ingest"),
    "qc": StageDefinition("qc", ("ingest",), "voyager_flyby.stages.qc"),
    "opus": StageDefinition("opus", ("ingest",), "voyager_flyby.stages.opus"),
    "horizons": StageDefinition(
        "horizons",
        ("ingest",),
        "voyager_flyby.stages.horizons",
        stage_scoped=True,
    ),
    "normalize": StageDefinition(
        "normalize",
        ("ingest", "qc"),
        "voyager_flyby.stages.normalize",
    ),
    "cog": StageDefinition("cog", ("ingest", "qc"), "voyager_flyby.stages.cog"),
}


def get_stage(name: str) -> StageDefinition:
    try:
        return STAGES[name]
    except KeyError as error:
        choices = ", ".join(STAGES)
        raise ValueError(f"unknown stage {name!r}; choose one of: {choices}") from error


def stage_module(name: str) -> ModuleType:
    return importlib.import_module(get_stage(name).module_name)


def dependency_order(names: str | list[str] | tuple[str, ...]) -> list[str]:
    """Return a cycle-checked topological order including *names*."""
    requested = [names] if isinstance(names, str) else list(names)
    order: list[str] = []
    temporary: set[str] = set()
    permanent: set[str] = set()

    def visit(name: str) -> None:
        stage = get_stage(name)
        if name in permanent:
            return
        if name in temporary:
            raise ValueError(f"cycle in pipeline dependency graph at {name!r}")
        temporary.add(name)
        for dependency in stage.dependencies:
            visit(dependency)
        temporary.remove(name)
        permanent.add(name)
        order.append(name)

    for requested_name in requested:
        visit(requested_name)
    return order


def run_stage(
    name: str,
    *,
    include_dependencies: bool = True,
    db_path: str | Path | None = None,
) -> None:
    """Run one stage, optionally preceded by its dependencies."""
    order = dependency_order(name) if include_dependencies else [get_stage(name).name]
    for stage_name in order:
        stage_module(stage_name).run(db_path=db_path)


def run_all(*, db_path: str | Path | None = None) -> None:
    """Run every registered stage once in topological order."""
    for name in dependency_order(list(STAGES)):
        stage_module(name).run(db_path=db_path)


def downstream_stages(name: str) -> list[str]:
    """Return all transitive dependants in pipeline order."""
    get_stage(name)
    found: set[str] = set()
    frontier = [name]
    while frontier:
        upstream = frontier.pop()
        for candidate, definition in STAGES.items():
            if upstream in definition.dependencies and candidate not in found:
                found.add(candidate)
                frontier.append(candidate)
    return [stage for stage in dependency_order(list(STAGES)) if stage in found]


def mark_dirty(
    connection: sqlite3.Connection,
    stage: str,
    *,
    product_id: str | None = None,
    cascade: bool = False,
) -> dict[str, int]:
    """Remove completion state from a stage and optionally its dependants."""
    definition = get_stage(stage)
    if definition.stage_scoped and product_id is not None:
        raise ValueError(f"stage {stage!r} does not accept a product ID")
    targets = [stage]
    if cascade:
        targets.extend(downstream_stages(stage))
    deleted: dict[str, int] = {}
    with connection:
        for target in targets:
            target_definition = get_stage(target)
            target_product = "" if target_definition.stage_scoped else product_id
            deleted[target] = db.clear_completion(
                connection,
                target,
                target_product if product_id is not None else None,
            )
    return deleted


def status(
    connection: sqlite3.Connection,
) -> list[tuple[str, int, int]]:
    """Return ``(stage, done, pending)`` in pipeline order."""
    results: list[tuple[str, int, int]] = []
    for name in dependency_order(list(STAGES)):
        module = stage_module(name)
        product_ids = set(module.input_product_ids(connection))
        complete = db.completed_product_ids(connection, name)
        if hasattr(module, "artifact_exists"):
            complete = {
                product_id
                for product_id in complete
                if module.artifact_exists(product_id)
            }
        done = len(product_ids & complete)
        results.append((name, done, len(product_ids - complete)))
    return results
