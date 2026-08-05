from datetime import UTC, datetime

import pytest

from voyager_flyby import db, pipeline


def test_registry_and_graph_order() -> None:
    assert tuple(pipeline.STAGES) == (
        "ingest",
        "qc",
        "opus",
        "horizons",
        "normalize",
        "cog",
    )
    assert pipeline.STAGES["horizons"].is_singleton
    assert pipeline.STAGES["normalize"].depends_on == ("ingest", "qc")
    assert pipeline.STAGES["cog"].depends_on == ("ingest", "qc")
    assert pipeline.topological_order("normalize") == ("ingest", "qc", "normalize")
    assert pipeline.topological_order() == (
        "ingest",
        "qc",
        "opus",
        "horizons",
        "normalize",
        "cog",
    )


def test_dependency_execution_is_serial_and_deduplicated() -> None:
    calls = []
    runners = {name: lambda name=name: calls.append(name) for name in pipeline.STAGES}
    order = pipeline.run_dependencies("cog", runners)
    assert order == ("ingest", "qc", "cog")
    assert calls == ["ingest", "qc", "cog"]


def test_unknown_stage_and_missing_runner_are_rejected() -> None:
    with pytest.raises(ValueError, match="unknown pipeline stage"):
        pipeline.topological_order("bogus")
    with pytest.raises(ValueError, match="no runner supplied"):
        pipeline.run_dependencies("qc", {"ingest": lambda: None})


def test_run_pending_is_sorted_resumable_and_transactional(tmp_path) -> None:
    connection = db.connect(tmp_path / "state.sqlite")
    connection.execute("CREATE TABLE output (product_id TEXT PRIMARY KEY)")
    calls = []

    def process(conn, product_id):
        calls.append(product_id)
        conn.execute("INSERT OR REPLACE INTO output VALUES (?)", (product_id,))

    assert pipeline.run_pending(connection, "ingest", ["B", "A", "B"], process) == (
        "A",
        "B",
    )
    assert pipeline.run_pending(connection, "ingest", ["A", "B"], process) == ()
    assert calls == ["A", "B"]

    def fail(conn, product_id):
        conn.execute("INSERT INTO output VALUES (?)", (product_id,))
        raise RuntimeError("failed")

    with pytest.raises(RuntimeError, match="failed"):
        pipeline.run_pending(connection, "ingest", ["C"], fail)
    assert (
        connection.execute("SELECT 1 FROM output WHERE product_id = 'C'").fetchone()
        is None
    )
    assert not db.is_complete(connection, "ingest", "C")


def test_missing_artifact_overrides_completion(tmp_path) -> None:
    connection = db.connect(tmp_path / "state.sqlite")
    with connection:
        db.record_completion(connection, "ingest", "A")
        db.record_completion(connection, "ingest", "B")
    existing = {"A"}
    assert pipeline.pending_inputs(
        connection,
        "ingest",
        ["A", "B", "C"],
        artifact_exists=lambda product_id: product_id in existing,
    ) == ("B", "C")


def test_singleton_pending_run_and_validation(tmp_path) -> None:
    connection = db.connect(tmp_path / "state.sqlite")
    calls = []
    assert pipeline.pending_inputs(connection, "horizons") == ("",)
    assert pipeline.run_pending(
        connection,
        "horizons",
        None,
        lambda _conn, product_id: calls.append(product_id),
    ) == ("",)
    assert pipeline.pending_inputs(connection, "horizons") == ()
    assert calls == [""]
    with pytest.raises(ValueError, match="stage-scoped marker"):
        pipeline.pending_inputs(connection, "horizons", ["A"])
    with pytest.raises(ValueError, match="eligible product IDs"):
        pipeline.pending_inputs(connection, "qc")


def _seed_all_state(connection) -> None:
    instant = datetime(1980, 1, 1, tzinfo=UTC)
    with connection:
        for stage, metadata in pipeline.STAGES.items():
            keys = ("",) if metadata.is_singleton else ("A", "B")
            for product_id in keys:
                db.record_completion(
                    connection,
                    stage,
                    product_id,
                    completed_at=instant,
                )


def test_mark_dirty_one_product_and_whole_stage(tmp_path) -> None:
    connection = db.connect(tmp_path / "state.sqlite")
    _seed_all_state(connection)
    assert pipeline.mark_dirty("qc", "A", connection=connection) == (
        pipeline.DirtyMarker("qc", "A"),
    )
    assert db.completed_product_ids(connection, "qc") == {"B"}
    assert pipeline.mark_dirty("opus", connection=connection) == (
        pipeline.DirtyMarker("opus", "A"),
        pipeline.DirtyMarker("opus", "B"),
    )
    assert db.completed_product_ids(connection, "opus") == set()


def test_product_cascade_propagates_and_clears_singleton(tmp_path) -> None:
    connection = db.connect(tmp_path / "state.sqlite")
    _seed_all_state(connection)
    removed = pipeline.mark_dirty("ingest", "A", cascade=True, connection=connection)
    assert removed == (
        pipeline.DirtyMarker("ingest", "A"),
        pipeline.DirtyMarker("qc", "A"),
        pipeline.DirtyMarker("opus", "A"),
        pipeline.DirtyMarker("horizons", ""),
        pipeline.DirtyMarker("normalize", "A"),
        pipeline.DirtyMarker("cog", "A"),
    )
    assert db.completed_product_ids(connection, "ingest") == {"B"}
    assert db.completed_product_ids(connection, "qc") == {"B"}
    assert db.completed_product_ids(connection, "opus") == {"B"}
    assert db.completed_product_ids(connection, "horizons") == set()
    assert db.completed_product_ids(connection, "normalize") == {"B"}
    assert db.completed_product_ids(connection, "cog") == {"B"}


def test_whole_stage_cascade_deletes_every_descendant_marker(tmp_path) -> None:
    connection = db.connect(tmp_path / "state.sqlite")
    _seed_all_state(connection)
    pipeline.mark_dirty("qc", cascade=True, connection=connection)
    assert db.completed_product_ids(connection, "ingest") == {"A", "B"}
    assert db.completed_product_ids(connection, "opus") == {"A", "B"}
    assert db.completed_product_ids(connection, "horizons") == {""}
    assert db.completed_product_ids(connection, "qc") == set()
    assert db.completed_product_ids(connection, "normalize") == set()
    assert db.completed_product_ids(connection, "cog") == set()


def test_mark_dirty_rejects_invalid_scope(tmp_path) -> None:
    connection = db.connect(tmp_path / "state.sqlite")
    with pytest.raises(ValueError, match="stage-scoped"):
        pipeline.mark_dirty("horizons", "A", connection=connection)
    with pytest.raises(ValueError, match="reserved"):
        pipeline.mark_dirty("qc", "", connection=connection)


def test_status_counts_only_eligible_and_honors_artifacts(tmp_path) -> None:
    connection = db.connect(tmp_path / "state.sqlite")
    with connection:
        db.record_completion(connection, "ingest", "A")
        db.record_completion(connection, "ingest", "STALE")
        db.record_completion(connection, "horizons", "")

    ingest = pipeline.status_for_stage(
        connection,
        "ingest",
        ["A", "B"],
        artifact_exists=lambda product_id: product_id == "A",
    )
    assert ingest == pipeline.StageStatus("ingest", "product", done=1, pending=1)
    assert ingest.total == 2
    assert pipeline.status_for_stage(connection, "horizons") == pipeline.StageStatus(
        "horizons", "singleton", done=1, pending=0
    )


def test_pipeline_status_has_fixed_order_and_requires_all_stages(tmp_path) -> None:
    connection = db.connect(tmp_path / "state.sqlite")
    eligibility = {
        stage: None if metadata.is_singleton else []
        for stage, metadata in pipeline.STAGES.items()
    }
    statuses = pipeline.pipeline_status(connection, eligibility)
    assert tuple(status.stage for status in statuses) == tuple(pipeline.STAGES)
    assert statuses[3].total == 1
    with pytest.raises(ValueError, match="missing pipeline stage"):
        pipeline.pipeline_status(connection, {"ingest": []})
