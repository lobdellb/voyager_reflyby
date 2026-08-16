"""Fixed pipeline graph, resumability, dirtying, and status."""

from __future__ import annotations

import importlib
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from voyager_flyby import config
from voyager_flyby.db import delete_completion, is_complete


@dataclass(frozen=True)
class StageDefinition:
    name: str
    depends_on: tuple[str, ...]
    stage_scoped: bool = False


STAGES: dict[str, StageDefinition] = {
    "ingest": StageDefinition("ingest", ()),
    "qc": StageDefinition("qc", ("ingest",)),
    "opus": StageDefinition("opus", ("ingest",)),
    "horizons": StageDefinition("horizons", ("ingest",), stage_scoped=True),
    "normalize": StageDefinition("normalize", ("ingest", "qc")),
    "cog": StageDefinition("cog", ("ingest", "qc")),
}


def get_stage(name: str) -> StageDefinition:
    try:
        return STAGES[name]
    except KeyError as error:
        choices = ", ".join(STAGES)
        raise ValueError(
            f"unknown stage {name!r}; expected one of: {choices}"
        ) from error


def _stage_module(name: str):
    get_stage(name)
    return importlib.import_module(f"voyager_flyby.stages.{name}")


def input_ids(connection: sqlite3.Connection, stage_name: str) -> list[str]:
    definition = get_stage(stage_name)
    if definition.stage_scoped:
        return [""] if _has_metadata(connection) else []
    module = _stage_module(stage_name)
    finder: Callable[[sqlite3.Connection], list[str]] = module.input_ids
    return finder(connection)


def _has_metadata(connection: sqlite3.Connection) -> bool:
    try:
        row = connection.execute("SELECT 1 FROM image_metadata LIMIT 1").fetchone()
    except sqlite3.OperationalError:
        return False
    return row is not None


def artifact_exists(stage_name: str, product_id: str) -> bool:
    if stage_name == "ingest":
        return (Path(config.IMAGES_DIR) / f"{product_id}.pkl").is_file()
    if stage_name == "opus":
        return (Path(config.EXTERNAL_DIR) / "opus" / f"{product_id}.json").is_file()
    if stage_name == "horizons":
        return (Path(config.EXTERNAL_DIR) / "horizons" / "state.txt").is_file()
    return True


def effectively_complete(
    connection: sqlite3.Connection,
    stage_name: str,
    product_id: str,
) -> bool:
    return is_complete(connection, stage_name, product_id) and artifact_exists(
        stage_name,
        product_id,
    )


def pending_ids(connection: sqlite3.Connection, stage_name: str) -> list[str]:
    return [
        product_id
        for product_id in input_ids(connection, stage_name)
        if not effectively_complete(connection, stage_name, product_id)
    ]


def run_stage(stage_name: str) -> int:
    module = _stage_module(stage_name)
    return int(module.run())


def descendants(stage_name: str) -> list[str]:
    get_stage(stage_name)
    found: set[str] = set()
    frontier = [stage_name]
    while frontier:
        upstream = frontier.pop(0)
        for name, definition in STAGES.items():
            if upstream in definition.depends_on and name not in found:
                found.add(name)
                frontier.append(name)
    return [name for name in STAGES if name in found]


def mark_dirty(
    connection: sqlite3.Connection,
    stage_name: str,
    *,
    product_id: str | None = None,
    cascade: bool = False,
) -> dict[str, int]:
    definition = get_stage(stage_name)
    if definition.stage_scoped and product_id is not None:
        raise ValueError(f"stage {stage_name!r} is stage-scoped; omit --product")

    names = [stage_name]
    if cascade:
        names.extend(descendants(stage_name))

    deleted: dict[str, int] = {}
    with connection:
        for name in names:
            target = product_id
            if target is not None and STAGES[name].stage_scoped:
                target = ""
            deleted[name] = delete_completion(connection, name, target)
    return deleted


def status(connection: sqlite3.Connection) -> list[tuple[str, int, int]]:
    result = []
    for name in STAGES:
        identifiers = input_ids(connection, name)
        done = sum(
            effectively_complete(connection, name, product_id)
            for product_id in identifiers
        )
        result.append((name, done, len(identifiers) - done))
    return result
