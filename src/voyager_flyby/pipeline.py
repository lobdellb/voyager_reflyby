"""Stage base class, dependency graph, dirty-tracking, and freshness (turn 35).

Every processing step is a Stage with a fixed name, a single output table
(or a mutation of an existing table), and declared upstream dependencies.
No cross-stage parallelism: stages run one at a time, dependencies first.

**Stale inputs are loud** (turn 35 brief §5, `KI-45`). Three mechanisms keep a
layer computed against one upstream from being combined with another:

* **config fingerprints** -- each stage's config key set is *derived* from its
  code (`configscan`), minus a per-stage `config_exclude`, plus its hand-bumped
  `VERSION`. The values are recorded in `stage_config`. A stage seen for the
  first time records a baseline and is not dirtied (Q11); afterwards any
  difference dirties it with cascade, and the new fingerprint is recorded **in
  the same transaction** as the dirty, so an interrupted re-run does not
  re-dirty rows it already redid.
* **consumed-input stamps** -- a stage that consumes another layer's geometry
  stores, per row, the upstream values it used (`Stage.stamps`). A stamp that
  differs from the current upstream value by more than `STAMP_TOL`, or is NULL,
  marks that row stale. A `chained` stage (`register`, whose chain carries
  state forward) is dirtied from the earliest stale frame in film order to the
  end.
* **the expensive gate** -- a stage flagged `expensive` with pending work,
  whether dirtied or never run, is not started without `yes=True`
  (`--yes`): `NeedsConfirmation` says why and the task layer exits non-zero.

`run_with_deps` and `run_all` apply all three (`run_stages`); there is no other
way to run a stage (no side doors, brief §5.1). `freshness` reports the same
conditions **read-only** -- it never dirties, records or creates anything --
for `inv status` and `inv export`.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import NamedTuple

from voyager_flyby import configscan, db

# A stamp further than this from the current upstream value is stale (brief §5.3).
STAMP_TOL = 1e-9

# The `config_exclude` reason for a file-system location: the stage's output
# depends on what is *at* the path, which its own completion rows track, not on
# the path string -- and a path is absolute, so including it would dirty (and
# cascade from) the stage whenever the repo or cache moved.
LOCATION_REASON = (
    "a file-system location, not a value that shapes output; including it would "
    "dirty the stage (and cascade) whenever the repo or cache moved"
)

STAGE_SCOPED = ""  # the pending id meaning "the stage as a whole" (as pipeline_state uses it)


class Stage:
    """A resumable pipeline stage.

    Subclasses set `name` and `depends_on`, and implement `run(conn)`.
    `run` must itself skip already-completed work (via pipeline_state) and
    record completion rows in the same transaction as its data writes.

    Turn 35 additions:

    * `table` -- its output table (None for `qc`, which mutates image_metadata).
    * `VERSION` -- bump by hand when a code change alters the output (Q13); it is
      part of the config fingerprint, so a bump dirties the stage.
    * `expensive` -- gate the stage behind `--yes` when it has pending work (Q10).
    * `cost` -- what a full run costs, for the gate's message.
    * `config_exclude` -- `{key: one-line reason}` for derived config keys whose
      value cannot affect the output. Every key must be in the derived set.
    * `stamps` -- `{own column: (upstream table, column)}`: per-row consumed
      inputs, compared with the current upstream value.
    * `chained` -- stamp-dirtying runs from the earliest stale frame (film
      order) to the end, because each row depends on the one before it.
    * `pending(conn)` -- product_ids still to do. Default: is_used minus done.
      `{""}` means "the stage as a whole" (never run, or its input does not
      exist yet).
    * `scope(conn)` -- the product_ids whose stamps matter (None: every row).
    """

    name: str = ""
    depends_on: tuple[str, ...] = ()
    table: str | None = None
    VERSION: int = 1
    expensive: bool = False
    cost: str = ""
    config_exclude: dict[str, str] = {}
    stamps: dict[str, tuple[str, str]] = {}
    chained: bool = False

    def run(self, conn: sqlite3.Connection) -> None:
        raise NotImplementedError

    def config_keys(self) -> set[str]:
        """The derived config keys this stage's fingerprint covers (minus exclusions)."""
        return configscan.config_keys(type(self).__module__) - set(self.config_exclude)

    def pending(self, conn: sqlite3.Connection) -> set[str]:
        if not db.table_exists(conn, "image_metadata"):
            return {STAGE_SCOPED}
        used = {
            r[0] for r in conn.execute("SELECT product_id FROM image_metadata WHERE is_used = 1")
        }
        return used - db.done_ids(conn, self.name)

    def scope(self, conn: sqlite3.Connection) -> set[str] | None:
        return None


class WholeFilmStage(Stage):
    """A stage computed over the whole film at once (turn 40), with one completion
    row (`product_id = ''`).

    Its inputs are other stages' rows and the hand pins, which a per-frame dirty or
    a stamp cannot reach, so when it runs it records a digest of exactly what it
    consumed (`db.record_inputs`, in the same transaction as its data and its
    completion row), and it is pending whenever the current digest differs. Its
    `run` returns at once when it is not pending, since `run_stages` calls every
    stage in the order. Saving
    a pin therefore makes `orb_solve` pending, and `inv export` refuses until it
    has re-run.
    """

    def inputs_digest(self, conn: sqlite3.Connection) -> str | None:
        """A digest of everything the stage reads; None while its inputs do not exist."""
        raise NotImplementedError

    def pending(self, conn: sqlite3.Connection) -> set[str]:
        if STAGE_SCOPED not in db.done_ids(conn, self.name):
            return {STAGE_SCOPED}
        current = self.inputs_digest(conn)
        if current is None or current != db.recorded_inputs(conn, self.name):
            return {STAGE_SCOPED}
        return set()


def all_products_pending(
    conn: sqlite3.Connection, stage: str, present: set[str] | None = None, suffix: str = ""
) -> set[str]:
    """Every image_metadata product minus done -- for stages that process the
    whole archive, not just is_used. `present` (file names in a raw/cache
    directory) makes a done product whose file is missing count as pending, as
    the stage itself treats it."""
    if not db.table_exists(conn, "image_metadata"):
        return {STAGE_SCOPED}
    ids = {r[0] for r in conn.execute("SELECT product_id FROM image_metadata")}
    if not ids:
        return {STAGE_SCOPED}
    done = db.done_ids(conn, stage)
    if present is not None:
        done = {pid for pid in done if f"{pid}{suffix}" in present}
    return ids - done


def listdir(path: Path) -> set[str]:
    """File names in `path` (empty if it does not exist): one directory read
    instead of a stat per product, which on this cache is 6 s against 0.1 s."""
    try:
        return set(os.listdir(path))
    except FileNotFoundError:
        return set()


def film_ids(conn: sqlite3.Connection) -> list[str] | None:
    """The film's frame list, in order, or None if it cannot be built yet
    (tables missing, nothing is_used, unnormalized film frames). Read-only."""
    from voyager_flyby import placement

    try:
        return [r["product_id"] for r in placement.select_rows(conn)]
    except (RuntimeError, sqlite3.OperationalError):
        return None


def registry() -> dict[str, Stage]:
    """All stages, in pipeline order. Imported lazily to avoid import cycles."""
    from voyager_flyby.stages.cog import CogStage
    from voyager_flyby.stages.horizons import HorizonsStage
    from voyager_flyby.stages.ingest import IngestStage
    from voyager_flyby.stages.normalize import NormalizeStage
    from voyager_flyby.stages.opus import OpusStage
    from voyager_flyby.stages.orb_blemishes import OrbBlemishesStage
    from voyager_flyby.stages.orb_features import OrbFeaturesStage
    from voyager_flyby.stages.orb_links import OrbLinksStage
    from voyager_flyby.stages.orb_matches import OrbMatchesStage
    from voyager_flyby.stages.orb_solve import OrbSolveStage
    from voyager_flyby.stages.qc import QcStage
    from voyager_flyby.stages.register import RegisterStage
    from voyager_flyby.stages.register_jump import RegisterJumpStage
    from voyager_flyby.stages.rotation_fix import RotationFixStage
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
        RegisterJumpStage(),
        OrbFeaturesStage(),
        OrbBlemishesStage(),
        OrbMatchesStage(),
        RotationFixStage(),
        OrbLinksStage(),
        OrbSolveStage(),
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


def full_order(stages: dict[str, Stage]) -> list[str]:
    """Every stage once, each after its dependencies."""
    order: list[str] = []
    for name in stages:
        for dep in dependency_order(stages, name):
            if dep not in order:
                order.append(dep)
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


# --------------------------------------------------------------------------
# config fingerprints (brief §5.2)
# --------------------------------------------------------------------------

VERSION_KEY = "__VERSION__"


def config_fingerprint(stage: Stage) -> dict[str, str]:
    """`{key: repr(value)}` over the stage's derived keys, plus `__VERSION__`."""
    from voyager_flyby import config

    fp = {k: repr(getattr(config, k)) for k in sorted(stage.config_keys()) if hasattr(config, k)}
    fp[VERSION_KEY] = repr(stage.VERSION)
    return fp


def config_changes(conn: sqlite3.Connection, stage: Stage) -> list[str] | None:
    """Human-readable differences between the recorded and current fingerprint.

    None when nothing is recorded yet (no baseline: not a change). Read-only.
    """
    recorded = db.recorded_config(conn, stage.name)
    if not recorded:
        return None
    current = config_fingerprint(stage)
    out = []
    for k in sorted(set(recorded) | set(current)):
        old, new = recorded.get(k), current.get(k)
        if old == new:
            continue
        if old is None:
            out.append(f"{k} newly read (now {new})")
        elif new is None:
            out.append(f"{k} no longer read (was {old})")
        else:
            out.append(f"{k} changed {old} → {new}")
    return out


# --------------------------------------------------------------------------
# consumed-input stamps (brief §5.3)
# --------------------------------------------------------------------------


def stamp_report(conn: sqlite3.Connection, stage: Stage) -> tuple[set[str], list[str]]:
    """(stale product_ids, one reason per offending stamp column). Read-only.

    A stamp is stale when it is NULL -- including when its column has not been
    added to an existing table yet -- or differs from the upstream value by
    more than `STAMP_TOL`. Only rows with an upstream row are compared, and
    only those in `stage.scope(conn)` when that is not None.
    """
    if not stage.stamps or not stage.table or not db.table_exists(conn, stage.table):
        return set(), []
    have = set(db.table_columns(conn, stage.table))
    scope = stage.scope(conn)
    scope = set(scope) if scope is not None else None
    stale: set[str] = set()
    reasons = []
    for col, (up, ucol) in stage.stamps.items():
        if not db.table_exists(conn, up):
            continue
        t, u = stage.table, up
        if col not in have:
            rows = [
                (r[0], True)
                for r in conn.execute(
                    f"SELECT t.product_id FROM {t} t JOIN {u} u USING (product_id)"
                )
            ]
        else:
            rows = conn.execute(
                f"SELECT t.product_id, t.{col} IS NULL FROM {t} t JOIN {u} u USING (product_id) "
                f"WHERE t.{col} IS NULL OR ABS(t.{col} - u.{ucol}) > ?",
                (STAMP_TOL,),
            ).fetchall()
        if scope is not None:
            rows = [r for r in rows if r[0] in scope]
        if not rows:
            continue
        stale.update(r[0] for r in rows)
        n_null = sum(1 for r in rows if r[1])
        n_diff = len(rows) - n_null
        if n_diff:
            reasons.append(f"{col} ≠ {up}.{ucol} on {n_diff} frame(s)")
        if n_null:
            what = "" if col in have else " (column not added yet)"
            reasons.append(f"{col}: {n_null} frame(s) have no stamp{what}")
    return stale, reasons


# --------------------------------------------------------------------------
# freshness: the read-only report (brief §5.4)
# --------------------------------------------------------------------------


class Stale(NamedTuple):
    stage: str
    kind: str  # "config" | "stamp" | "pending"
    product_ids: tuple[str, ...]  # () for a stage-wide config change; ("",) = whole stage
    reason: str


def _pending_reason(stage: Stage, conn: sqlite3.Connection, pending: set[str]) -> str:
    if pending == {STAGE_SCOPED}:
        if not db.done_ids(conn, stage.name):
            return "never run (or its input does not exist yet)"
        if isinstance(stage, WholeFilmStage):
            return "its inputs have changed since it ran"
        return "the stage as a whole is pending"
    return f"{len(pending)} item(s) pending"


def freshness(
    conn: sqlite3.Connection,
    names: list[str] | None = None,
    stages: dict[str, Stage] | None = None,
) -> list[Stale]:
    """Every config, stamp and pending problem of `names` (default: all stages).

    **Read-only**: it never dirties, records or creates anything, so it is safe
    on a read-only connection (`inv status`) and inside `run_export`.
    """
    stages = stages if stages is not None else registry()
    out: list[Stale] = []
    for n in names if names is not None else list(stages):
        _check_stage(stages, n)
        stage = stages[n]
        changes = config_changes(conn, stage)
        if changes:
            out.append(Stale(n, "config", (), "config changed: " + "; ".join(changes)))
        ids, reasons = stamp_report(conn, stage)
        if ids:
            out.append(Stale(n, "stamp", tuple(sorted(ids)), "; ".join(reasons)))
        pending = stage.pending(conn)
        if pending:
            out.append(
                Stale(n, "pending", tuple(sorted(pending)), _pending_reason(stage, conn, pending))
            )
    return out


def format_stale(s: Stale, sample: int = 3) -> str:
    eg = [p for p in s.product_ids if p][:sample]
    tail = f"  e.g. {', '.join(eg)}" if eg else ""
    return f"{s.stage:<24} {s.kind:<8} {s.reason}{tail}"


# --------------------------------------------------------------------------
# running: auto-dirty, then the expensive gate (brief §5.5)
# --------------------------------------------------------------------------


class NeedsConfirmation(RuntimeError):
    """An expensive stage has pending work and `yes` was not given.

    `stages` names every blocked stage. The task layer prints the message and
    exits non-zero without a traceback.
    """

    def __init__(self, message: str, stages: list[str]):
        super().__init__(message)
        self.stages = stages


def reconcile_config(
    conn: sqlite3.Connection, order: list[str], stages: dict[str, Stage]
) -> dict[str, list[str]]:
    """Bootstrap or auto-dirty each stage in `order` by its config fingerprint.

    A stage with nothing recorded records its baseline and is not dirtied
    (Q11). A changed one is dirtied with cascade and its new fingerprint is
    recorded in the **same transaction**. Returns `{stage: [why]}` for every
    stage dirtied (cascaded ones included), for the gate's message.
    """
    why: dict[str, list[str]] = {}
    for n in order:
        stage = stages[n]
        current = config_fingerprint(stage)
        changes = config_changes(conn, stage)
        if changes is None:
            db.record_config(conn, n, current)
            conn.commit()
            print(f"[pipeline] {n}: recorded config baseline ({len(current) - 1} key(s) + VERSION)")
            continue
        if not changes:
            continue
        dependents = sorted(dependents_of(stages, n))
        for t in [n, *dependents]:
            conn.execute("DELETE FROM pipeline_state WHERE stage = ?", (t,))
        db.record_config(conn, n, current)
        conn.commit()
        cascade = f" (cascade: {', '.join(dependents)})" if dependents else ""
        print(f"[pipeline] {n}: dirtied because {'; '.join(changes)}{cascade}")
        why.setdefault(n, []).append("config changed: " + "; ".join(changes))
        for t in dependents:
            why.setdefault(t, []).append(f"cascade from {n}'s config change")
    return why


def dirty_stale_stamps(
    conn: sqlite3.Connection, name: str, stages: dict[str, Stage]
) -> list[str] | None:
    """Mark `name`'s stale-stamped rows dirty (cascading by product). Returns
    the reasons, or None if nothing is stale.

    A `chained` stage is dirtied from the earliest stale frame in film order to
    the end of the film, because each row carries the previous one's state.
    """
    stage = stages[name]
    ids, reasons = stamp_report(conn, stage)
    if not ids:
        return None
    targets = set(ids)
    where = ""
    if stage.chained:
        film = film_ids(conn)
        if film is not None:
            first = next((i for i, pid in enumerate(film) if pid in ids), None)
            if first is not None:
                targets = set(film[first:]) | ids
                where = f"; dirtied from film frame {first} ({film[first]}) to the end"
    dependents = sorted(dependents_of(stages, name))
    deleted = {t: db.clear_states(conn, t, sorted(targets)) for t in [name, *dependents]}
    conn.commit()
    cascade = f" (cascade: {', '.join(dependents)})" if dependents else ""
    print(
        f"[pipeline] {name}: {len(ids)} row(s) have stale stamps: {'; '.join(reasons)}{where}: "
        f"{len(targets)} frame(s), {deleted[name]} completion row(s) cleared{cascade}"
    )
    return reasons


def _gate_line(conn: sqlite3.Connection, stage: Stage, pending: set[str], why: list[str]) -> str:
    what = (
        _pending_reason(stage, conn, pending)
        if pending == {STAGE_SCOPED}
        else f"{len(pending)} item(s) pending"
    )
    reasons = (
        "; ".join(why)
        if why
        else ("never run" if not db.done_ids(conn, stage.name) else "not yet computed")
    )
    cost = f" (~{stage.cost})" if stage.cost else ""
    return (
        f"{stage.name}: {what} ({reasons}). This is an expensive stage{cost}. "
        f"Re-run with --yes to start it."
    )


def run_stages(
    conn: sqlite3.Connection,
    order: list[str],
    stages: dict[str, Stage],
    yes: bool = False,
) -> None:
    """Run `order` (upstream first) through the auto-dirty and the expensive gate.

    1. Config: bootstrap or dirty every stage in `order` (`reconcile_config`).
    2. Stamps: dirty every stale row (`dirty_stale_stamps`).
    3. Gate, up front: if any expensive stage in `order` has pending work and
       not `yes`, raise `NeedsConfirmation` naming all of them, before
       anything runs.
    4. Run each stage, re-checking its stamps and the gate just before it
       (an upstream stage that just ran may have changed what it consumed).
    """
    why = reconcile_config(conn, order, stages)
    for n in order:
        r = dirty_stale_stamps(conn, n, stages)
        if r:
            why.setdefault(n, []).append("stale stamps: " + "; ".join(r))

    if not yes:
        blocked = []
        for n in order:
            stage = stages[n]
            if stage.expensive:
                pending = stage.pending(conn)
                if pending:
                    blocked.append((n, _gate_line(conn, stage, pending, why.get(n, []))))
        if blocked:
            raise NeedsConfirmation("\n".join(line for _, line in blocked), [n for n, _ in blocked])

    for n in order:
        stage = stages[n]
        r = dirty_stale_stamps(conn, n, stages)
        if r:
            why.setdefault(n, []).append("stale stamps: " + "; ".join(r))
        if stage.expensive and not yes:
            pending = stage.pending(conn)
            if pending:
                raise NeedsConfirmation(_gate_line(conn, stage, pending, why.get(n, [])), [n])
        print(f"[pipeline] running stage: {n}")
        stage.run(conn)


def run_with_deps(
    conn: sqlite3.Connection,
    name: str,
    stages: dict[str, Stage] | None = None,
    yes: bool = False,
) -> None:
    """Run a stage after everything it depends on, through `run_stages`."""
    stages = stages if stages is not None else registry()
    run_stages(conn, dependency_order(stages, name), stages, yes=yes)


def run_all(
    conn: sqlite3.Connection, stages: dict[str, Stage] | None = None, yes: bool = False
) -> None:
    """Every stage exactly once, in dependency order, through the same gate.

    Each stage runs once rather than `run_with_deps` per stage, which would
    re-run every upstream stage for each downstream one -- and a completed
    stage is only *nearly* free (ingest re-verifies every archive).
    """
    stages = stages if stages is not None else registry()
    run_stages(conn, full_order(stages), stages, yes=yes)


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
