"""Stage base class, dependency graph, dirty-tracking.

Every processing step is a Stage with a fixed name, a single output table
(or a mutation of an existing table), and declared upstream dependencies.
No cross-stage parallelism: stages run one at a time, dependencies first.
"""

import sqlite3

from voyager_flyby import db


class Stage:
    """A resumable pipeline stage.

    Subclasses set `name` and `depends_on`, and implement `run(conn)`.
    `run` must itself skip already-completed work (via pipeline_state) and
    record completion rows in the same transaction as its data writes.
    """

    name: str = ""
    depends_on: tuple[str, ...] = ()

    def run(self, conn: sqlite3.Connection) -> None:
        raise NotImplementedError


def registry() -> dict[str, Stage]:
    """All stages, in pipeline order. Imported lazily to avoid import cycles."""
    from voyager_flyby.stages.cog import CogStage
    from voyager_flyby.stages.horizons import HorizonsStage
    from voyager_flyby.stages.ingest import IngestStage
    from voyager_flyby.stages.limb_fit import LimbFitStage
    from voyager_flyby.stages.normalize import NormalizeStage
    from voyager_flyby.stages.opus import OpusStage
    from voyager_flyby.stages.qc import QcStage
    from voyager_flyby.stages.register import RegisterStage
    from voyager_flyby.stages.saturn_centered_scaled import SaturnCenteredScaledStage
    from voyager_flyby.stages.spice import SpiceStage

    stages = [
        IngestStage(),
        QcStage(),
        OpusStage(),
        HorizonsStage(),
        NormalizeStage(),
        CogStage(),
        SpiceStage(),
        SaturnCenteredScaledStage(),
        RegisterStage(),
        # limb_fit (turn 22) is an experiment, not a pipeline input -- nothing
        # downstream reads it. Registered here so dependency-order/mark-dirty
        # tooling treats it like any other stage; deliberately left out of
        # `inv run-all`'s sweep (tasks.py) so it never becomes a silent cost of
        # an ordinary rebuild -- run it explicitly via `inv limb-fit`.
        LimbFitStage(),
    ]
    return {s.name: s for s in stages}


def _check_stage(stages: dict[str, Stage], name: str) -> None:
    if name not in stages:
        raise KeyError(f"unknown stage {name!r}; stages are: {', '.join(stages)}")


def dependency_order(stages: dict[str, Stage], name: str) -> list[str]:
    """`name` plus its transitive dependencies, upstream first."""
    _check_stage(stages, name)
    order: list[str] = []

    def visit(n: str) -> None:
        if n in order:
            return
        for dep in stages[n].depends_on:
            visit(dep)
        order.append(n)

    visit(name)
    return order


def dependents_of(stages: dict[str, Stage], name: str) -> set[str]:
    """Every stage that transitively depends on `name` (not including it)."""
    _check_stage(stages, name)
    out: set[str] = set()
    changed = True
    while changed:
        changed = False
        for s in stages.values():
            if s.name in out:
                continue
            if any(dep == name or dep in out for dep in s.depends_on):
                out.add(s.name)
                changed = True
    return out


def run_with_deps(
    conn: sqlite3.Connection, name: str, stages: dict[str, Stage] | None = None
) -> None:
    """Run a stage after running everything it depends on (each is a no-op if complete)."""
    stages = stages if stages is not None else registry()
    for n in dependency_order(stages, name):
        print(f"[pipeline] running stage: {n}")
        stages[n].run(conn)


def mark_dirty(
    conn: sqlite3.Connection,
    name: str,
    product_id: str | None = None,
    cascade: bool = False,
    stages: dict[str, Stage] | None = None,
) -> dict[str, int]:
    """Delete pipeline_state rows so work gets redone.

    No product_id: all rows for the stage. With cascade: also every stage that
    transitively depends on it (same product filter). Returns rows deleted per stage.
    """
    stages = stages if stages is not None else registry()
    _check_stage(stages, name)
    targets = [name] + sorted(dependents_of(stages, name)) if cascade else [name]
    return {t: db.clear_state(conn, t, product_id) for t in targets}
