"""Shared synchronous stage and dirty-tracking behavior."""

from __future__ import annotations

import sqlite3
from abc import ABC, abstractmethod
from dataclasses import dataclass

from voyager_flyby.db import completed_product_ids

STAGE_DEPENDENCIES: dict[str, tuple[str, ...]] = {
    "ingest": (),
    "qc": ("ingest",),
    "opus": ("ingest",),
    "horizons": ("ingest",),
    "normalize": ("ingest", "qc"),
    "cog": ("ingest", "qc"),
}
STAGE_SCOPED = frozenset({"horizons"})


@dataclass(frozen=True)
class RunStats:
    """Counts from one stage invocation."""

    processed: int
    skipped: int


class Stage(ABC):
    """Base class for simple per-item synchronous stages."""

    name: str

    @abstractmethod
    def setup(self, connection: sqlite3.Connection) -> None:
        """Create this stage's output schema."""

    @abstractmethod
    def input_product_ids(self, connection: sqlite3.Connection) -> set[str]:
        """Return the stage's current logical input set."""

    @abstractmethod
    def process_one(
        self,
        connection: sqlite3.Connection,
        product_id: str,
    ) -> None:
        """Process one product and write its output and completion state."""

    def output_is_available(self, product_id: str) -> bool:
        """Check non-database output needed for a completed item."""

        return True

    def run(self, connection: sqlite3.Connection) -> RunStats:
        self.setup(connection)
        inputs = self.input_product_ids(connection)
        completed = completed_product_ids(connection, self.name)
        pending = {
            product_id
            for product_id in inputs
            if product_id not in completed or not self.output_is_available(product_id)
        }
        for product_id in sorted(pending):
            self.process_one(connection, product_id)
        return RunStats(processed=len(pending), skipped=len(inputs - pending))


def validate_stage_name(stage: str) -> None:
    if stage not in STAGE_DEPENDENCIES:
        choices = ", ".join(STAGE_DEPENDENCIES)
        raise ValueError(f"unknown stage {stage!r}; choose one of: {choices}")


def topological_stages() -> tuple[str, ...]:
    """Return the fixed graph in dependency order."""

    result: list[str] = []
    remaining = set(STAGE_DEPENDENCIES)
    while remaining:
        ready = [
            stage
            for stage in STAGE_DEPENDENCIES
            if stage in remaining
            if set(STAGE_DEPENDENCIES[stage]).issubset(result)
        ]
        if not ready:
            raise RuntimeError("pipeline dependency graph contains a cycle")
        result.extend(ready)
        remaining.difference_update(ready)
    return tuple(result)


def transitive_dependents(stage: str) -> tuple[str, ...]:
    validate_stage_name(stage)
    found: set[str] = set()
    frontier = [stage]
    while frontier:
        upstream = frontier.pop()
        for candidate, dependencies in STAGE_DEPENDENCIES.items():
            if upstream in dependencies and candidate not in found:
                found.add(candidate)
                frontier.append(candidate)
    order = topological_stages()
    return tuple(candidate for candidate in order if candidate in found)


def mark_dirty(
    connection: sqlite3.Connection,
    stage: str,
    *,
    product_id: str | None = None,
    cascade: bool = False,
) -> dict[str, int]:
    """Remove completion rows and return per-stage deletion counts."""

    validate_stage_name(stage)
    if product_id is not None and stage in STAGE_SCOPED:
        raise ValueError(f"stage {stage!r} is stage-scoped; omit --product")

    affected = (stage, *transitive_dependents(stage)) if cascade else (stage,)
    deleted: dict[str, int] = {}
    with connection:
        for affected_stage in affected:
            if product_id is None:
                cursor = connection.execute(
                    "DELETE FROM pipeline_state WHERE stage = ?",
                    (affected_stage,),
                )
            else:
                affected_product = "" if affected_stage in STAGE_SCOPED else product_id
                cursor = connection.execute(
                    """
                    DELETE FROM pipeline_state
                    WHERE stage = ? AND product_id = ?
                    """,
                    (affected_stage, affected_product),
                )
            deleted[affected_stage] = cursor.rowcount
    return deleted
