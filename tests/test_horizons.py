from __future__ import annotations

import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from voyager_flyby import config
from voyager_flyby.db import connect
from voyager_flyby.pipeline import RunStats
from voyager_flyby.stages.horizons import (
    HorizonsStage,
    image_time_range,
    parse_vectors,
    request_params,
)
from voyager_flyby.stages.ingest import ensure_schema

FIXTURE = Path(__file__).parent / "fixtures/horizons_vectors.txt"


def _connection_with_times(*times: datetime | None):
    connection = connect(":memory:")
    ensure_schema(connection)
    for index, value in enumerate(times):
        connection.execute(
            """
            INSERT INTO image_metadata (
                product_id, instrument_name, image_time, pvl_json
            )
            VALUES (?, ?, ?, '{}')
            """,
            (f"P{index}", config.INSTRUMENT_NA, value),
        )
    connection.commit()
    return connection


def test_parse_horizons_fixture() -> None:
    rows = parse_vectors(FIXTURE.read_text(encoding="utf-8"))

    assert len(rows) == 3
    assert rows[0] == (
        datetime(1980, 11, 12, tzinfo=UTC),
        1.0,
        2.0,
        3.0,
        4.0,
        5.0,
        6.0,
    )


def test_horizons_cached_load_coverage_and_resume(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    external = tmp_path / "external"
    raw_path = external / "horizons/state.txt"
    raw_path.parent.mkdir(parents=True)
    shutil.copyfile(FIXTURE, raw_path)
    connection = _connection_with_times(
        datetime(1980, 11, 12, 0, 5, tzinfo=UTC),
        datetime(1980, 11, 13, tzinfo=UTC),
        None,
    )
    stage = HorizonsStage(external_dir=external)

    first = stage.run(connection)
    second = stage.run(connection)

    assert first == RunStats(processed=1, skipped=0)
    assert second == RunStats(processed=0, skipped=1)
    assert connection.execute("SELECT COUNT(*) FROM horizons_state").fetchone()[0] == 3
    assert "NULL time" in caplog.text
    assert "outside Horizons coverage" in caplog.text


def test_image_range_padding_and_request_parameters() -> None:
    first = datetime(1980, 11, 10, 1, 2, 3, tzinfo=UTC)
    last = datetime(1980, 11, 12, 4, 5, 6, tzinfo=UTC)
    start, stop = image_time_range(_connection_with_times(last, None, first))
    params = request_params(start, stop)

    assert start == first - timedelta(days=config.HORIZONS_PAD_DAYS)
    assert stop == last + timedelta(days=config.HORIZONS_PAD_DAYS)
    assert params["COMMAND"] == "'-31'"
    assert params["CENTER"] == "'500@6'"
    assert params["START_TIME"] == "'1980-11-09 01:02:03'"
    assert params["STOP_TIME"] == "'1980-11-13 04:05:06'"
    assert params["STEP_SIZE"] == "'10 min'"
    assert params["TIME_TYPE"] == "UT"


def test_no_image_timestamps_fails_before_fetch(tmp_path: Path) -> None:
    stage = HorizonsStage(external_dir=tmp_path)

    with pytest.raises(ValueError, match="without image timestamps"):
        stage.run(_connection_with_times(None))


def test_malformed_horizons_table_fails() -> None:
    with pytest.raises(ValueError, match="complete vector table"):
        parse_vectors("no markers")


@pytest.mark.integration
def test_live_horizons_vectors() -> None:
    stage = HorizonsStage()
    start = datetime(1980, 11, 12, tzinfo=UTC)
    raw = stage._fetch(start, start + timedelta(minutes=20))

    assert len(parse_vectors(raw)) == 3
