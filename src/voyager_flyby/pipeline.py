"""Stage graph, resumability, dirtying, and status reporting."""

from __future__ import annotations

import importlib
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from voyager_flyby import config, db


@dataclass(frozen=True)
class StageSpec:
    name: str
    depends_on: tuple[str, ...] = ()
    stage_scoped: bool = False


STAGES: dict[str, StageSpec] = {
    "ingest": StageSpec("ingest"),
    "qc": StageSpec("qc", ("ingest",)),
    "opus": StageSpec("opus", ("ingest",)),
    "horizons": StageSpec("horizons", ("ingest",), stage_scoped=True),
    "normalize": StageSpec("normalize", ("ingest", "qc")),
    "cog": StageSpec("cog", ("ingest", "qc")),
}


def _validate_graph() -> None:
    for stage in STAGES.values():
        unknown = set(stage.depends_on) - STAGES.keys()
        if unknown:
            raise ValueError(
                f"{stage.name} has unknown dependencies: {sorted(unknown)}"
            )
    topological_order()


def topological_order(selected: set[str] | None = None) -> list[str]:
    selected = set(STAGES) if selected is None else selected
    order: list[str] = []
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(name: str) -> None:
        if name in visiting:
            raise ValueError(f"cycle in stage graph at {name}")
        if name in visited:
            return
        if name not in STAGES:
            raise ValueError(f"unknown stage: {name}")
        visiting.add(name)
        for dependency in STAGES[name].depends_on:
            visit(dependency)
        visiting.remove(name)
        visited.add(name)
        if name in selected:
            order.append(name)

    for stage_name in STAGES:
        if stage_name in selected:
            visit(stage_name)
    return order


def dependents(stage: str) -> set[str]:
    if stage not in STAGES:
        raise ValueError(f"unknown stage: {stage}")
    found: set[str] = set()
    frontier = [stage]
    while frontier:
        current = frontier.pop()
        for candidate in STAGES.values():
            if current in candidate.depends_on and candidate.name not in found:
                found.add(candidate.name)
                frontier.append(candidate.name)
    return found


def stage_module(stage: str):
    if stage not in STAGES:
        raise ValueError(f"unknown stage: {stage}")
    return importlib.import_module(f"voyager_flyby.stages.{stage}")


def run_stage(stage: str, connection: sqlite3.Connection | None = None) -> int:
    """Run one stage; task-level dependency execution remains in Invoke."""
    owns_connection = connection is None
    if connection is None:
        connection = db.connect()
    try:
        return int(stage_module(stage).run(connection))
    finally:
        if owns_connection:
            connection.close()


def dirty(
    connection: sqlite3.Connection,
    stage: str,
    product_id: str | None = None,
    *,
    cascade: bool = False,
) -> int:
    if stage not in STAGES:
        raise ValueError(f"unknown stage: {stage}")
    affected = {stage}
    if cascade:
        affected |= dependents(stage)

    removed = 0
    with db.transaction(connection):
        for affected_stage in topological_order(affected):
            state_product = "" if STAGES[affected_stage].stage_scoped else product_id
            removed += db.delete_state(
                connection, [affected_stage], product_id=state_product
            )
    return removed


def _artifact_is_valid(stage: str, product_id: str) -> bool:
    if stage == "ingest":
        return (config.IMAGES_DIR / f"{product_id}.pkl").is_file()
    if stage == "opus":
        return (config.EXTERNAL_DIR / "opus" / f"{product_id}.json").is_file()
    if stage == "horizons":
        return (config.EXTERNAL_DIR / "horizons" / "state.txt").is_file()
    return True


def pending_ids(
    connection: sqlite3.Connection, stage: str, candidates: list[str]
) -> list[str]:
    completed = db.completed_product_ids(connection, stage)
    return [
        product_id
        for product_id in candidates
        if product_id not in completed or not _artifact_is_valid(stage, product_id)
    ]


def status(connection: sqlite3.Connection) -> list[dict[str, int | str]]:
    result: list[dict[str, int | str]] = []
    for stage in topological_order():
        module = stage_module(stage)
        module.setup(connection)
        candidates = list(module.input_ids(connection))
        pending = pending_ids(connection, stage, candidates)
        result.append(
            {
                "stage": stage,
                "done": len(candidates) - len(pending),
                "pending": len(pending),
            }
        )
    return result


def atomic_path(target: Path) -> Path:
    """Return a same-directory temporary path suitable for atomic replacement."""
    target.parent.mkdir(parents=True, exist_ok=True)
    return target.with_name(f".{target.name}.tmp")


_validate_graph()
