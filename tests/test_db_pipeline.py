from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from voyager_flyby import db, pipeline
from voyager_flyby.stages import horizons


def test_datetime_round_trip_is_aware_utc(tmp_path):
    connection = db.connect(tmp_path / "cache.sqlite")
    connection.execute("CREATE TABLE example(time TIMESTAMP)")
    source = datetime(1980, 11, 12, 12, 30, tzinfo=UTC)
    connection.execute("INSERT INTO example VALUES (?)", (source,))
    actual = connection.execute("SELECT time FROM example").fetchone()["time"]
    assert actual == source
    assert actual.tzinfo is UTC


def test_naive_datetime_is_rejected(tmp_path):
    connection = db.connect(tmp_path / "cache.sqlite")
    connection.execute("CREATE TABLE example(time TIMESTAMP)")
    with pytest.raises(ValueError, match="timezone-aware"):
        connection.execute("INSERT INTO example VALUES (?)", (datetime(1980, 1, 1),))


def test_readonly_connection_preserves_types_and_rejects_writes(tmp_path):
    database = tmp_path / "cache.sqlite"
    connection = db.connect(database)
    connection.execute("CREATE TABLE example(time TIMESTAMP)")
    timestamp = datetime(1980, 1, 1, tzinfo=UTC)
    connection.execute("INSERT INTO example VALUES (?)", (timestamp,))
    connection.commit()
    readonly = db.connect_readonly(database)
    assert readonly.execute("SELECT time FROM example").fetchone()[0] == timestamp
    with pytest.raises(sqlite3.OperationalError, match=r"readonly|read-only"):
        readonly.execute("DELETE FROM example")


def test_horizons_interpolation_and_bounds(tmp_path):
    connection = db.connect(tmp_path / "cache.sqlite")
    horizons.setup(connection)
    start = datetime(1980, 1, 1, tzinfo=UTC)
    end = start + timedelta(minutes=10)
    connection.executemany(
        "INSERT INTO horizons_state VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            (start, 0, 10, 20, 1, 2, 3),
            (end, 10, 30, 50, 3, 4, 5),
        ],
    )
    exact, reason = db.horizons_state_at(start, connection=connection)
    assert reason is None
    assert exact == (0, 10, 20, 1, 2, 3)
    middle, reason = db.horizons_state_at(
        start + timedelta(minutes=5), connection=connection
    )
    assert reason is None
    assert middle == pytest.approx((5, 20, 35, 2, 3, 4))
    missing, reason = db.horizons_state_at(
        start - timedelta(seconds=1), connection=connection
    )
    assert missing is None
    assert "outside Horizons coverage" in reason


def test_horizons_helper_handles_missing_table(tmp_path):
    connection = db.connect(tmp_path / "cache.sqlite")
    state, reason = db.horizons_state_at(
        datetime(1980, 1, 1, tzinfo=UTC), connection=connection
    )
    assert state is None
    assert reason == "Horizons state has not been loaded"


def test_dependency_order_and_run_are_serial(monkeypatch):
    calls = []
    modules = {
        name: SimpleNamespace(run=lambda *, db_path=None, name=name: calls.append(name))
        for name in pipeline.STAGES
    }
    monkeypatch.setattr(pipeline, "stage_module", lambda name: modules[name])
    pipeline.run_stage("normalize")
    assert calls == ["ingest", "qc", "normalize"]
    assert pipeline.dependency_order(["cog", "opus"]) == [
        "ingest",
        "qc",
        "cog",
        "opus",
    ]


def test_mark_dirty_product_and_transitive_cascade(tmp_path):
    connection = db.connect(tmp_path / "cache.sqlite")
    with connection:
        for stage in pipeline.STAGES:
            key = "" if pipeline.STAGES[stage].stage_scoped else "P1"
            db.mark_completed(connection, stage, key)
    deleted = pipeline.mark_dirty(connection, "ingest", product_id="P1", cascade=True)
    assert deleted == {
        "ingest": 1,
        "qc": 1,
        "opus": 1,
        "horizons": 1,
        "normalize": 1,
        "cog": 1,
    }
    assert connection.execute("SELECT COUNT(*) FROM pipeline_state").fetchone()[0] == 0


def test_mark_dirty_without_cascade_and_stage_scope_validation(tmp_path):
    connection = db.connect(tmp_path / "cache.sqlite")
    with connection:
        db.mark_completed(connection, "qc", "P1")
        db.mark_completed(connection, "normalize", "P1")
    assert pipeline.mark_dirty(connection, "qc", product_id="P1") == {"qc": 1}
    assert db.completed_product_ids(connection, "normalize") == {"P1"}
    with pytest.raises(ValueError, match="does not accept"):
        pipeline.mark_dirty(connection, "horizons", product_id="P1")


def test_unknown_stage_is_clear_error():
    with pytest.raises(ValueError, match="unknown stage"):
        pipeline.get_stage("wat")
