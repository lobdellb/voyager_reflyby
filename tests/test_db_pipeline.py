from datetime import UTC, datetime

from voyager_flyby import db, pipeline


def test_timestamp_round_trip_is_aware(connection):
    connection.execute("CREATE TABLE sample(time TIMESTAMP)")
    expected = datetime(1980, 11, 12, 3, 4, 5, tzinfo=UTC)
    connection.execute("INSERT INTO sample VALUES (?)", (expected,))
    actual = connection.execute("SELECT time FROM sample").fetchone()["time"]
    assert actual == expected
    assert actual.tzinfo is UTC


def test_stage_graph_order_and_dependents():
    assert pipeline.topological_order() == [
        "ingest",
        "qc",
        "opus",
        "horizons",
        "normalize",
        "cog",
    ]
    assert pipeline.dependents("qc") == {"normalize", "cog"}


def test_product_dirty_cascades_to_stage_scoped_state(connection):
    for stage, spec in pipeline.STAGES.items():
        db.mark_complete(connection, stage, "" if spec.stage_scoped else "PID")
        if not spec.stage_scoped:
            db.mark_complete(connection, stage, "OTHER")
    connection.commit()

    removed = pipeline.dirty(connection, "ingest", "PID", cascade=True)

    assert removed == 6
    remaining = {
        (row["stage"], row["product_id"])
        for row in connection.execute("SELECT stage, product_id FROM pipeline_state")
    }
    assert remaining == {
        (stage, "OTHER")
        for stage, spec in pipeline.STAGES.items()
        if not spec.stage_scoped
    }


def test_dirty_entire_stage_without_cascade(connection):
    db.mark_complete(connection, "qc", "A")
    db.mark_complete(connection, "qc", "B")
    db.mark_complete(connection, "cog", "A")
    connection.commit()
    assert pipeline.dirty(connection, "qc") == 2
    assert db.completed_product_ids(connection, "qc") == set()
    assert db.completed_product_ids(connection, "cog") == {"A"}


def test_pending_requires_artifact(connection):
    db.mark_complete(connection, "ingest", "MISSING.IMG")
    connection.commit()
    assert pipeline.pending_ids(connection, "ingest", ["MISSING.IMG"]) == [
        "MISSING.IMG"
    ]
