"""Stage registry, dependency graph, dirty-tracking."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from voyager_flyby import db

logger = logging.getLogger(__name__)

Runner = Callable[..., Any]


@dataclass
class Stage:
    name: str
    depends_on: tuple[str, ...] = ()
    runner: Runner | None = None
    # True if stage uses product_id='' for stage-scoped completion
    stage_scoped: bool = False


_STAGES: dict[str, Stage] = {}


def register_stage(
    name: str,
    depends_on: tuple[str, ...] = (),
    *,
    stage_scoped: bool = False,
) -> Callable[[Runner], Runner]:
    """Decorator to register a stage runner."""

    def deco(fn: Runner) -> Runner:
        _STAGES[name] = Stage(
            name=name,
            depends_on=depends_on,
            runner=fn,
            stage_scoped=stage_scoped,
        )
        return fn

    return deco


def get_stage(name: str) -> Stage:
    if name not in _STAGES:
        _ensure_stages_loaded()
    if name not in _STAGES:
        raise KeyError(f"unknown stage: {name}")
    return _STAGES[name]


def list_stages() -> list[str]:
    _ensure_stages_loaded()
    return list(_STAGES.keys())


def _ensure_stages_loaded() -> None:
    if _STAGES:
        return
    from voyager_flyby.stages import (  # noqa: F401
        cog,
        horizons,
        ingest,
        normalize,
        opus,
        qc,
    )


def dependents_of(stage: str) -> list[str]:
    """Stages that directly depend on `stage`."""
    _ensure_stages_loaded()
    return [s.name for s in _STAGES.values() if stage in s.depends_on]


def transitive_dependents(stage: str) -> list[str]:
    """All stages that transitively depend on `stage` (not including stage)."""
    _ensure_stages_loaded()
    found: list[str] = []
    stack = dependents_of(stage)
    seen: set[str] = set()
    while stack:
        name = stack.pop()
        if name in seen:
            continue
        seen.add(name)
        found.append(name)
        stack.extend(dependents_of(name))
    return found


def topological_order(through: str | None = None) -> list[str]:
    """Return stage names in dependency order.

    If `through` is set, only include that stage and its transitive dependencies.
    """
    _ensure_stages_loaded()
    if through is not None:
        needed: set[str] = set()

        def collect(name: str) -> None:
            if name in needed:
                return
            for dep in get_stage(name).depends_on:
                collect(dep)
            needed.add(name)

        collect(through)
        names = needed
    else:
        names = set(_STAGES.keys())

    remaining = set(names)
    ordered: list[str] = []
    while remaining:
        ready = [n for n in remaining if all(d not in remaining for d in get_stage(n).depends_on)]
        if not ready:
            raise RuntimeError(f"cycle in stage dependencies among {remaining}")
        ready.sort()
        for n in ready:
            ordered.append(n)
            remaining.remove(n)
    return ordered


def mark_dirty(
    conn: Any,
    stage: str,
    product_id: str | None = None,
    *,
    cascade: bool = False,
) -> dict[str, int]:
    """Delete pipeline_state rows for stage (and optionally cascade).

    - No product_id: delete all rows for the stage (and cascade stages if set).
    - With product_id: delete that product for the stage; if cascade, also delete
      that product_id from all transitive dependents.
    """
    targets: list[tuple[str, str | None]] = [(stage, product_id)]
    if cascade:
        for dep in transitive_dependents(stage):
            targets.append((dep, product_id))
    counts: dict[str, int] = {}
    for s, pid in targets:
        n = db.clear_stage(conn, s, pid)
        counts[s] = counts.get(s, 0) + n
    return counts


def run_stage(
    name: str,
    *,
    conn: Any | None = None,
    **kwargs: Any,
) -> Any:
    """Run a registered stage. Opens a connection if not provided."""
    stage = get_stage(name)
    if stage.runner is None:
        raise RuntimeError(f"stage {name} has no runner")
    own_conn = conn is None
    if own_conn:
        conn = db.connect()
        db.ensure_schema(conn)
    try:
        logger.info("running stage %s", name)
        return stage.runner(conn=conn, **kwargs)
    finally:
        if own_conn and conn is not None:
            conn.close()


def run_all(*, through: str | None = None, conn: Any | None = None) -> None:
    """Run pipeline stages in dependency order.

    By default runs the full stage registry (ingest, qc, opus, horizons,
    normalize, cog). If ``through`` is set, only that stage and its
    transitive dependencies are run.
    """
    for name in topological_order(through=through):
        run_stage(name, conn=conn)
