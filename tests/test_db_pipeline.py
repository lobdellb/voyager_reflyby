from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from tests.conftest import insert_metadata
from voyager_flyby import config
from voyager_flyby.db import (
    connect,
    horizons_state_at,
    is_complete,
    record_completion,
)
from voyager_flyby.pipeline import descendants, mark_dirty, status
from voyager_flyby.stages.horizons import setup as setup_horizons


def test_aware_timestamp_round_trip(tmp_path: Path) -> None:
    connection = connect(tmp_path / "db.sqlite")
    connection.execute("CREATE TABLE times(value TIMESTAMP)")
    expected = datetime(1980, 11, 1, 2, 3, 4, tzinfo=UTC)
    connection.execute("INSERT INTO times VALUES (?)", (expected,))
    actual = connection.execute("SELECT value FROM times").fetchone()["value"]
    assert actual == expected
    assert actual.tzinfo is UTC


def test_naive_timestamp_is_rejected(tmp_path: Path) -> None:
    connection = connect(tmp_path / "db.sqlite")
    connection.execute("CREATE TABLE times(value TIMESTAMP)")
    with pytest.raises(ValueError, match="naive"):
        connection.execute("INSERT INTO times VALUES (?)", (datetime(1980, 1, 1),))


def test_horizons_interpolation_and_ranges(tmp_path: Path) -> None:
    connection = connect(tmp_path / "db.sqlite")
    setup_horizons(connection)
    start = datetime(1980, 11, 1, tzinfo=UTC)
    stop = start + timedelta(minutes=10)
    connection.executemany(
        "INSERT INTO horizons_state VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            (start, 0, 10, 20, 1, 2, 3),
            (stop, 10, 30, 50, 3, 4, 5),
        ],
    )
    exact, reason = horizons_state_at(start, connection)
    assert reason is None
    assert exact == (0, 10, 20, 1, 2, 3)
    middle, reason = horizons_state_at(start + timedelta(minutes=5), connection)
    assert reason is None
    assert middle == (5, 20, 35, 2, 3, 4)
    assert horizons_state_at(start - timedelta(seconds=1), connection)[0] is None
    assert (
        "before"
        in horizons_state_at(
            start - timedelta(seconds=1),
            connection,
        )[1]
    )
    assert (
        "after"
        in horizons_state_at(
            stop + timedelta(seconds=1),
            connection,
        )[1]
    )


def test_dirty_cascade_maps_product_to_stage_scope(
    isolated_paths: Path,
) -> None:
    connection = connect()
    insert_metadata(connection, "A_GEOMED.IMG")
    for stage in ("ingest", "qc", "opus", "normalize", "cog"):
        record_completion(connection, stage, "A_GEOMED.IMG")
    record_completion(connection, "horizons", "")
    connection.commit()

    deleted = mark_dirty(
        connection,
        "ingest",
        product_id="A_GEOMED.IMG",
        cascade=True,
    )
    assert deleted == {
        "ingest": 1,
        "qc": 1,
        "opus": 1,
        "horizons": 1,
        "normalize": 1,
        "cog": 1,
    }
    assert not is_complete(connection, "horizons", "")


def test_whole_stage_dirty_and_graph(isolated_paths: Path) -> None:
    connection = connect()
    for product in ("A", "B"):
        record_completion(connection, "qc", product)
        record_completion(connection, "normalize", product)
    connection.commit()
    assert descendants("qc") == ["normalize", "cog"]
    deleted = mark_dirty(connection, "qc", cascade=True)
    assert deleted == {"qc": 2, "normalize": 2, "cog": 0}


def test_stage_scoped_product_dirty_is_invalid(isolated_paths: Path) -> None:
    connection = connect()
    with pytest.raises(ValueError, match="stage-scoped"):
        mark_dirty(connection, "horizons", product_id="A")


def test_missing_artifact_overrides_state(isolated_paths: Path) -> None:
    from voyager_flyby.pipeline import effectively_complete

    connection = connect()
    record_completion(connection, "ingest", "A")
    connection.commit()
    assert not effectively_complete(connection, "ingest", "A")
    image_path = Path(config.IMAGES_DIR) / "A.pkl"
    image_path.parent.mkdir(parents=True)
    image_path.touch()
    assert effectively_complete(connection, "ingest", "A")


def test_status_uses_each_stage_input_set(isolated_paths: Path) -> None:
    connection = connect()
    insert_metadata(connection, "A", used=1)
    record_completion(connection, "qc", "A")
    connection.commit()
    assert status(connection) == [
        ("ingest", 0, 0),
        ("qc", 1, 0),
        ("opus", 0, 1),
        ("horizons", 0, 1),
        ("normalize", 0, 1),
        ("cog", 0, 1),
    ]
