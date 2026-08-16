from voyager_flyby.db import connect, mark_complete
from voyager_flyby.pipeline import (
    RunStats,
    Stage,
    mark_dirty,
    topological_stages,
    transitive_dependents,
)


class RecordingStage(Stage):
    name = "test"

    def __init__(self) -> None:
        self.inputs = {"b", "a"}
        self.processed: list[str] = []

    def setup(self, connection) -> None:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS output(product_id TEXT PRIMARY KEY)"
        )

    def input_product_ids(self, connection) -> set[str]:
        return self.inputs

    def process_one(self, connection, product_id: str) -> None:
        with connection:
            connection.execute(
                "INSERT OR REPLACE INTO output VALUES (?)",
                (product_id,),
            )
            mark_complete(connection, self.name, product_id)
        self.processed.append(product_id)


def test_stage_run_is_resumable() -> None:
    connection = connect(":memory:")
    stage = RecordingStage()

    first = stage.run(connection)
    second = stage.run(connection)

    assert first == RunStats(processed=2, skipped=0)
    assert second == RunStats(processed=0, skipped=2)
    assert stage.processed == ["a", "b"]


def test_dependency_order_and_dependents() -> None:
    assert topological_stages() == (
        "ingest",
        "qc",
        "opus",
        "horizons",
        "normalize",
        "cog",
    )
    assert transitive_dependents("ingest") == (
        "qc",
        "opus",
        "horizons",
        "normalize",
        "cog",
    )
    assert transitive_dependents("qc") == ("normalize", "cog")


def test_mark_dirty_product_cascades_to_singleton_stage() -> None:
    connection = connect(":memory:")
    for stage, product_id in (
        ("ingest", "P1"),
        ("qc", "P1"),
        ("opus", "P1"),
        ("horizons", ""),
        ("normalize", "P1"),
        ("cog", "P1"),
        ("ingest", "P2"),
    ):
        mark_complete(connection, stage, product_id)
    connection.commit()

    deleted = mark_dirty(
        connection,
        "ingest",
        product_id="P1",
        cascade=True,
    )

    remaining = {
        (row["stage"], row["product_id"])
        for row in connection.execute("SELECT stage, product_id FROM pipeline_state")
    }
    assert deleted == {
        "ingest": 1,
        "qc": 1,
        "opus": 1,
        "horizons": 1,
        "normalize": 1,
        "cog": 1,
    }
    assert remaining == {("ingest", "P2")}


def test_mark_dirty_without_product_removes_whole_stage_only() -> None:
    connection = connect(":memory:")
    for product_id in ("P1", "P2"):
        mark_complete(connection, "qc", product_id)
        mark_complete(connection, "normalize", product_id)
    connection.commit()

    deleted = mark_dirty(connection, "qc")

    assert deleted == {"qc": 2}
    assert (
        connection.execute(
            "SELECT COUNT(*) FROM pipeline_state WHERE stage = 'normalize'"
        ).fetchone()[0]
        == 2
    )
