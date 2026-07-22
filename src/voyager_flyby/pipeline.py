import abc
import sqlite3
from typing import Dict, List, Set

from voyager_flyby.db import clear_pipeline_state

DEPENDENCY_GRAPH: Dict[str, List[str]] = {
    "ingest": [],
    "qc": ["ingest"],
    "opus": ["ingest"],
    "horizons": ["ingest"],
    "normalize": ["ingest", "qc"],
    "cog": ["ingest", "qc"],
}


class Stage(abc.ABC):
    """
    Abstract base class for all pipeline stages.
    """

    @property
    @abc.abstractmethod
    def name(self) -> str:
        """The identifier name of the stage (e.g. 'ingest')."""
        pass

    @property
    @abc.abstractmethod
    def depends_on(self) -> List[str]:
        """List of stage names that must run before this stage."""
        pass

    @abc.abstractmethod
    def run(self, conn: sqlite3.Connection) -> None:
        """Run the stage logic."""
        pass


def get_transitive_downstream(stage_name: str) -> Set[str]:
    """
    Finds all stages that transitively depend on the given stage_name.
    Uses a standard BFS traversal on the dependency graph.
    """
    # Build adjacency list: parent -> list of children
    adj: Dict[str, List[str]] = {}
    for child, parents in DEPENDENCY_GRAPH.items():
        for p in parents:
            adj.setdefault(p, []).append(child)

    visited: Set[str] = set()
    queue = [stage_name]
    while queue:
        curr = queue.pop(0)
        for nxt in adj.get(curr, []):
            if nxt not in visited:
                visited.add(nxt)
                queue.append(nxt)
    return visited


def mark_stage_dirty(
    conn: sqlite3.Connection, stage_name: str, product_id: str = "", cascade: bool = False
) -> int:
    """
    Marks a stage (and optionally specific product_id) as dirty by clearing its pipeline_state.
    If cascade is True, also clears downstream stages that depend on this stage.
    Returns the total number of pipeline_state records deleted.
    """
    stages_to_clear = {stage_name}
    if cascade:
        stages_to_clear.update(get_transitive_downstream(stage_name))

    total_cleared = 0
    # Use a transaction for the entire dirtying operation
    conn.execute("BEGIN TRANSACTION;")
    try:
        for stage in stages_to_clear:
            # If product_id is empty, it means we clear the whole stage.
            # But wait: if a stage has stage-scoped state (like horizons, or if we want to clear the whole stage)
            # we delete everything by passing None to clear_pipeline_state if product_id is empty.
            pid_arg = None if product_id == "" else product_id
            total_cleared += clear_pipeline_state(conn, stage, pid_arg)
        conn.execute("COMMIT;")
    except Exception as e:
        conn.execute("ROLLBACK;")
        raise e

    return total_cleared
