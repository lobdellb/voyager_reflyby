"""Tests for cached JPL Horizons vector loading."""

from __future__ import annotations

import logging
import math
import sqlite3
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from pathlib import Path

import pytest
import requests

from voyager_flyby import config
from voyager_flyby.db import list_completed_product_ids
from voyager_flyby.pipeline import BaseStage, Pipeline
from voyager_flyby.stages import horizons as horizons_module
from voyager_flyby.stages.horizons import (
    HORIZONS_API_URL,
    HTTP_TIMEOUT_SECONDS,
    CoverageReport,
    HorizonsError,
    HorizonsStage,
    VectorSample,
    coverage_report,
    parse_vector_response,
    query_window,
)
from voyager_flyby.stages.ingest import IngestStage

FIXTURE_PATH = Path(__file__).parent / "fixtures/horizons/vector_response.txt"


class ExistingMetadataStage(BaseStage):
    """An ingest dependency that preserves synthetic metadata."""

    name = "ingest"

    def input_product_ids(self, connection: sqlite3.Connection) -> Iterable[str]:
        del connection
        return ()

    def process(
        self, connection: sqlite3.Connection, product_ids: Sequence[str]
    ) -> None:
        del connection, product_ids
        raise AssertionError("synthetic ingest has no work")


class FakeResponse:
    def __init__(
        self, text: str, *, error: requests.RequestException | None = None
    ) -> None:
        self.text = text
        self.error = error

    def raise_for_status(self) -> None:
        if self.error is not None:
            raise self.error


def insert_metadata(
    connection: sqlite3.Connection,
    product_id: str,
    image_time: datetime | None,
) -> None:
    connection.execute(
        """
        INSERT INTO image_metadata (
          product_id, instrument_name, image_time, pvl_json
        ) VALUES (?, ?, ?, '{}')
        """,
        (product_id, config.INSTRUMENT_NA, image_time),
    )


def prepare_metadata(
    connection: sqlite3.Connection,
    rows: Sequence[tuple[str, datetime | None]],
) -> None:
    IngestStage().setup(connection)
    for product_id, image_time in rows:
        insert_metadata(connection, product_id, image_time)
    connection.commit()


def build_pipeline(stage: HorizonsStage) -> Pipeline:
    return Pipeline([ExistingMetadataStage(), stage])


def fixture_text() -> str:
    return FIXTURE_PATH.read_text(encoding="utf-8")


def test_parse_fixture_has_all_vector_fields_and_utc_times() -> None:
    samples = parse_vector_response(fixture_text())

    assert samples == (
        VectorSample(
            datetime(1980, 11, 1, 0, 0, tzinfo=UTC),
            1_000_000.0,
            -2_000_000.0,
            3_000_000.0,
            1.25,
            -2.5,
            3.75,
        ),
        VectorSample(
            datetime(1980, 11, 1, 0, 10, tzinfo=UTC),
            1_000_750.0,
            -2_001_500.0,
            3_002_250.0,
            1.25,
            -2.5,
            3.75,
        ),
        VectorSample(
            datetime(1980, 11, 1, 0, 20, tzinfo=UTC),
            1_001_500.0,
            -2_003_000.0,
            3_004_500.0,
            1.25,
            -2.5,
            3.75,
        ),
    )


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ("not a vector response", "one \\$\\$SOE/\\$\\$EOE block"),
        ("$$SOE\n$$EOE\n", "contains no vector samples"),
        ("$$EOE\n$$SOE\n", "invalid vector-table block"),
        (
            "$$SOE\n1, A.D. 1980-Nov-01 00:00:00, 1, 2\n$$EOE\n",
            "expected 8 fields",
        ),
        (
            "$$SOE\n1, not-a-time, 1, 2, 3, 4, 5, 6\n$$EOE\n",
            "invalid Horizons calendar time",
        ),
        (
            "$$SOE\n1, A.D. 1980-Nov-01 00:00:00, nan, 2, 3, 4, 5, 6\n$$EOE\n",
            "non-finite Horizons x",
        ),
        (
            "$$SOE\n"
            "1, A.D. 1980-Nov-01 00:00:00, 1, 2, 3, 4, 5, 6\n"
            "2, A.D. 1980-Nov-01 00:00:00, 7, 8, 9, 10, 11, 12\n"
            "$$EOE\n",
            "strictly increasing",
        ),
    ],
)
def test_parser_rejects_empty_or_malformed_responses(raw: str, message: str) -> None:
    with pytest.raises(HorizonsError, match=message):
        parse_vector_response(raw)


def test_query_window_excludes_nulls_and_applies_padding(
    db_connection: sqlite3.Connection,
) -> None:
    prepare_metadata(
        db_connection,
        [
            ("NULL", None),
            ("LATE", datetime(1980, 11, 3, 18, tzinfo=UTC)),
            ("EARLY", datetime(1980, 11, 1, 6, tzinfo=UTC)),
        ],
    )

    assert query_window(db_connection) == (
        datetime(1980, 10, 31, 6, tzinfo=UTC),
        datetime(1980, 11, 4, 18, tzinfo=UTC),
    )


def test_no_dated_images_fails_before_fetch(
    db_connection: sqlite3.Connection,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prepare_metadata(db_connection, [("NULL", None)])
    raw_path = tmp_path / "horizons/state.txt"
    raw_path.parent.mkdir(parents=True)
    raw_path.write_text(fixture_text(), encoding="utf-8")
    stage = HorizonsStage(raw_path=raw_path)
    monkeypatch.setattr(
        horizons_module.requests,
        "get",
        lambda *args, **kwargs: pytest.fail("HTTP should not be called"),
    )

    with pytest.raises(HorizonsError, match="no dated images"):
        build_pipeline(stage).run(db_connection, "horizons")

    assert list_completed_product_ids(db_connection, "horizons") == []


def test_fetch_uses_exact_window_configuration_and_atomic_cache(
    db_connection: sqlite3.Connection,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prepare_metadata(
        db_connection,
        [
            ("A", datetime(1980, 11, 1, 6, tzinfo=UTC)),
            ("B", datetime(1980, 11, 3, 18, tzinfo=UTC)),
        ],
    )
    calls: list[tuple[str, dict[str, str], int]] = []

    def fake_get(url: str, *, params: dict[str, str], timeout: int) -> FakeResponse:
        calls.append((url, params, timeout))
        return FakeResponse(fixture_text())

    monkeypatch.setattr(horizons_module.requests, "get", fake_get)
    raw_path = tmp_path / "horizons/state.txt"
    stage = HorizonsStage(raw_path=raw_path)

    build_pipeline(stage).run(db_connection, "horizons")

    assert raw_path.read_text(encoding="utf-8") == fixture_text()
    assert not list(raw_path.parent.glob("*.tmp"))
    assert calls == [
        (
            HORIZONS_API_URL,
            {
                "format": "text",
                "COMMAND": "'-31'",
                "OBJ_DATA": "NO",
                "MAKE_EPHEM": "YES",
                "EPHEM_TYPE": "VECTORS",
                "CENTER": "'500@6'",
                "START_TIME": "'1980-10-31 06:00:00'",
                "STOP_TIME": "'1980-11-04 18:00:00'",
                "STEP_SIZE": "'10 min'",
                "TIME_DIGITS": "SECONDS",
                "TIME_TYPE": "UT",
                "CAL_TYPE": "GREGORIAN",
                "OUT_UNITS": "KM-S",
                "VEC_TABLE": "2",
                "VEC_LABELS": "NO",
                "CSV_FORMAT": "YES",
            },
            HTTP_TIMEOUT_SECONDS,
        )
    ]


@pytest.mark.integration
def test_live_fetch_parses_and_loads_real_horizons_vectors(
    db_connection: sqlite3.Connection,
    tmp_path: Path,
) -> None:
    image_time = datetime(1980, 11, 12, 23, 46, tzinfo=UTC)
    prepare_metadata(db_connection, [("LIVE_IMAGE", image_time)])
    raw_path = tmp_path / "horizons/state.txt"
    stage = HorizonsStage(raw_path=raw_path)

    try:
        runs = build_pipeline(stage).run(db_connection, "horizons")
    except HorizonsError as error:
        if "Horizons request failed" in str(error):
            pytest.skip(f"live Horizons service is unavailable: {error}")
        raise

    raw = raw_path.read_text(encoding="utf-8")
    samples = parse_vector_response(raw)
    loaded = db_connection.execute(
        "SELECT * FROM horizons_state ORDER BY time"
    ).fetchall()

    assert runs[-1].processed_product_ids == ("",)
    assert raw_path.is_relative_to(tmp_path)
    assert not tuple(raw_path.parent.glob("*.tmp"))
    assert len(loaded) == len(samples) > 1
    assert loaded[0]["time"] == samples[0].time
    assert loaded[-1]["time"] == samples[-1].time
    for row, sample in ((loaded[0], samples[0]), (loaded[-1], samples[-1])):
        assert (
            row["x_km"],
            row["y_km"],
            row["z_km"],
            row["vx_km_s"],
            row["vy_km_s"],
            row["vz_km_s"],
        ) == (
            sample.x_km,
            sample.y_km,
            sample.z_km,
            sample.vx_km_s,
            sample.vy_km_s,
            sample.vz_km_s,
        )
        assert all(
            math.isfinite(row[column])
            for column in (
                "x_km",
                "y_km",
                "z_km",
                "vx_km_s",
                "vy_km_s",
                "vz_km_s",
            )
        )
    assert samples[0].time <= image_time <= samples[-1].time
    assert list_completed_product_ids(db_connection, "horizons") == [""]


@pytest.mark.parametrize(
    "error",
    [
        requests.Timeout("timed out"),
        requests.HTTPError("503 service unavailable"),
    ],
)
def test_timeout_and_http_failure_leave_no_raw_or_state(
    db_connection: sqlite3.Connection,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    error: requests.RequestException,
) -> None:
    prepare_metadata(db_connection, [("A", datetime(1980, 11, 1, tzinfo=UTC))])

    def fake_get(*args: object, **kwargs: object) -> FakeResponse:
        if isinstance(error, requests.Timeout):
            raise error
        return FakeResponse("", error=error)

    monkeypatch.setattr(horizons_module.requests, "get", fake_get)
    raw_path = tmp_path / "horizons/state.txt"

    with pytest.raises(HorizonsError, match="Horizons request failed"):
        build_pipeline(HorizonsStage(raw_path=raw_path)).run(db_connection, "horizons")

    assert not raw_path.exists()
    assert list_completed_product_ids(db_connection, "horizons") == []


def test_malformed_fetched_response_is_not_cached_or_completed(
    db_connection: sqlite3.Connection,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prepare_metadata(db_connection, [("A", datetime(1980, 11, 1, tzinfo=UTC))])
    monkeypatch.setattr(
        horizons_module.requests,
        "get",
        lambda *args, **kwargs: FakeResponse("API error without a vector table"),
    )
    raw_path = tmp_path / "horizons/state.txt"

    with pytest.raises(HorizonsError, match="SOE"):
        build_pipeline(HorizonsStage(raw_path=raw_path)).run(db_connection, "horizons")

    assert not raw_path.exists()
    assert list_completed_product_ids(db_connection, "horizons") == []


def test_cache_dirty_reparse_missing_artifact_refetch_and_stage_scope(
    db_connection: sqlite3.Connection,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prepare_metadata(db_connection, [("A", datetime(1980, 11, 1, tzinfo=UTC))])
    calls = 0

    def fake_get(*args: object, **kwargs: object) -> FakeResponse:
        nonlocal calls
        calls += 1
        return FakeResponse(fixture_text())

    monkeypatch.setattr(horizons_module.requests, "get", fake_get)
    raw_path = tmp_path / "horizons/state.txt"
    stage = HorizonsStage(raw_path=raw_path)
    pipeline = build_pipeline(stage)

    first = pipeline.run(db_connection, "horizons")
    second = pipeline.run(db_connection, "horizons")
    assert first[-1].processed_product_ids == ("",)
    assert second[-1].processed_product_ids == ()
    assert calls == 1
    assert list_completed_product_ids(db_connection, "horizons") == [""]

    changed = fixture_text().replace("1.000000000E+06", "9.000000000E+06")
    raw_path.write_text(changed, encoding="utf-8")
    pipeline.mark_dirty(db_connection, "horizons")
    dirty = pipeline.run(db_connection, "horizons")
    assert dirty[-1].processed_product_ids == ("",)
    assert calls == 1
    assert (
        db_connection.execute(
            "SELECT x_km FROM horizons_state ORDER BY time LIMIT 1"
        ).fetchone()[0]
        == 9_000_000.0
    )

    raw_path.unlink()
    recovered = pipeline.run(db_connection, "horizons")
    assert recovered[-1].processed_product_ids == ("",)
    assert calls == 2


def test_load_replaces_stale_rows_and_reports_separate_coverage(
    db_connection: sqlite3.Connection,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    prepare_metadata(
        db_connection,
        [
            ("NULL", None),
            ("BEFORE", datetime(1980, 10, 31, 23, tzinfo=UTC)),
            ("INSIDE", datetime(1980, 11, 1, 0, 5, tzinfo=UTC)),
            ("AFTER", datetime(1980, 11, 1, 1, tzinfo=UTC)),
        ],
    )
    raw_path = tmp_path / "horizons/state.txt"
    raw_path.parent.mkdir(parents=True)
    raw_path.write_text(fixture_text(), encoding="utf-8")
    stage = HorizonsStage(raw_path=raw_path)
    stage.setup(db_connection)
    db_connection.execute(
        "INSERT INTO horizons_state VALUES (?, 0, 0, 0, 0, 0, 0)",
        (datetime(1970, 1, 1, tzinfo=UTC),),
    )
    db_connection.commit()

    with caplog.at_level(logging.WARNING, logger=horizons_module.__name__):
        build_pipeline(stage).run(db_connection, "horizons")

    assert (
        db_connection.execute("SELECT COUNT(*) FROM horizons_state").fetchone()[0] == 3
    )
    report = coverage_report(db_connection)
    assert report == CoverageReport(
        coverage_start=datetime(1980, 11, 1, 0, 0, tzinfo=UTC),
        coverage_end=datetime(1980, 11, 1, 0, 20, tzinfo=UTC),
        null_time_count=1,
        out_of_range_count=2,
        out_of_range_start=datetime(1980, 10, 31, 23, tzinfo=UTC),
        out_of_range_end=datetime(1980, 11, 1, 1, tzinfo=UTC),
    )
    assert "1 image row(s) have NULL image_time" in caplog.text
    assert "2 dated image row(s) are outside Horizons coverage" in caplog.text
    assert "out-of-range span 1980-10-31T23:00:00+00:00" in caplog.text


def test_vector_and_stage_state_changes_roll_back_together(
    db_connection: sqlite3.Connection,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prepare_metadata(db_connection, [("A", datetime(1980, 11, 1, tzinfo=UTC))])
    raw_path = tmp_path / "horizons/state.txt"
    raw_path.parent.mkdir(parents=True)
    raw_path.write_text(fixture_text(), encoding="utf-8")
    stage = HorizonsStage(raw_path=raw_path)
    stage.setup(db_connection)
    sentinel_time = datetime(1970, 1, 1, tzinfo=UTC)
    db_connection.execute(
        "INSERT INTO horizons_state VALUES (?, 7, 7, 7, 7, 7, 7)",
        (sentinel_time,),
    )
    db_connection.commit()
    monkeypatch.setattr(
        horizons_module,
        "mark_stage_complete",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("state failure")),
    )

    with pytest.raises(RuntimeError, match="state failure"):
        stage.process(db_connection, ("",))

    rows = db_connection.execute(
        "SELECT * FROM horizons_state ORDER BY time"
    ).fetchall()
    assert len(rows) == 1
    assert rows[0]["time"] == sentinel_time
    assert rows[0]["x_km"] == 7
    assert list_completed_product_ids(db_connection, "horizons") == []
