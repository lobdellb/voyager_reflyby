from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
import requests

from voyager_flyby import db, pipeline
from voyager_flyby.stages import horizons

FIXTURE = (
    Path(__file__).parent / "fixtures" / "horizons" / "voyager1_saturn_vectors.txt"
)
START = datetime(1980, 11, 12, 0, 0, tzinfo=UTC)


class FakeResponse:
    def __init__(
        self,
        text: str,
        *,
        error: requests.RequestException | None = None,
    ) -> None:
        self.text = text
        self.error = error

    def raise_for_status(self) -> None:
        if self.error is not None:
            raise self.error


class FakeGet:
    def __init__(self, responses: list[FakeResponse]) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[str, dict[str, str], tuple[float, float]]] = []

    def __call__(self, url, *, params, timeout):
        self.calls.append((url, params, timeout))
        if not self.responses:
            raise AssertionError("unexpected request")
        return self.responses.pop(0)


def _connection(tmp_path: Path, image_times=()):
    connection = db.connect(tmp_path / "cache.sqlite")
    connection.execute(
        """
        CREATE TABLE image_metadata (
            product_id TEXT PRIMARY KEY,
            image_time TIMESTAMP
        )
        """
    )
    connection.executemany(
        "INSERT INTO image_metadata VALUES (?, ?)",
        ((f"P{index}", image_time) for index, image_time in enumerate(image_times)),
    )
    connection.commit()
    return connection


def _cache_fixture(external_dir: Path) -> Path:
    path = horizons.cache_path(external_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(FIXTURE.read_bytes())
    return path


def test_schema_matches_contract_and_is_idempotent(tmp_path: Path) -> None:
    connection = _connection(tmp_path)
    horizons.setup_schema(connection)
    horizons.setup_schema(connection)

    columns = connection.execute("PRAGMA table_info(horizons_state)").fetchall()
    assert tuple((row["name"], row["type"]) for row in columns) == (
        ("time", "TIMESTAMP"),
        ("x_km", "REAL"),
        ("y_km", "REAL"),
        ("z_km", "REAL"),
        ("vx_km_s", "REAL"),
        ("vy_km_s", "REAL"),
        ("vz_km_s", "REAL"),
    )
    assert columns[0]["pk"] == 1


def test_request_window_uses_non_null_times_padding_and_utc(tmp_path: Path) -> None:
    central = START.astimezone(timezone(timedelta(hours=-6)))
    connection = _connection(
        tmp_path,
        (START + timedelta(hours=2), None, central),
    )

    assert horizons.request_window(connection) == (
        START - timedelta(days=1),
        START + timedelta(days=1, hours=2),
    )
    assert horizons.request_window(connection, pad_days=0.5) == (
        START - timedelta(hours=12),
        START + timedelta(hours=14),
    )


def test_request_window_errors_without_ingest_or_usable_times(tmp_path: Path) -> None:
    connection = db.connect(tmp_path / "missing.sqlite")
    with pytest.raises(horizons.HorizonsError, match="before ingest"):
        horizons.request_window(connection)

    connection = _connection(tmp_path / "second", (None, None))
    with pytest.raises(horizons.HorizonsError, match="no usable non-NULL"):
        horizons.request_window(connection)


def test_request_params_are_current_verified_vector_contract() -> None:
    params = horizons.request_params(START, START + timedelta(minutes=20))

    assert params == {
        "format": "text",
        "COMMAND": "'-31'",
        "CENTER": "'500@6'",
        "MAKE_EPHEM": "'YES'",
        "EPHEM_TYPE": "'VECTORS'",
        "START_TIME": "'1980-11-12 00:00:00'",
        "STOP_TIME": "'1980-11-12 00:20:00'",
        "STEP_SIZE": "'10 min'",
        "OUT_UNITS": "'KM-S'",
        "TIME_TYPE": "'UT'",
        "CSV_FORMAT": "'YES'",
        "VEC_TABLE": "'2'",
        "VEC_LABELS": "'YES'",
        "OBJ_DATA": "'NO'",
    }


def test_parse_fixture_has_utc_timestamps_and_km_s_values() -> None:
    vectors = horizons.parse_response(FIXTURE.read_bytes())

    assert len(vectors) == 3
    assert vectors[0] == horizons.StateVector(
        time=START,
        x_km=1_419_169.577179103,
        y_km=494_652.2339759861,
        z_km=-334_428.1141608908,
        vx_km_s=-16.16297783226819,
        vy_km_s=-4.172220113912539,
        vz_km_s=0.8435518599353063,
    )
    assert vectors[-1].time == START + timedelta(minutes=20)
    assert vectors[-1].vx_km_s == pytest.approx(-16.18096675913986)
    assert all(vector.time.tzinfo is UTC for vector in vectors)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda raw: raw.replace("KM-S", "AU-D"), "KM-S output units"),
        (
            lambda raw: raw.replace("Calendar Date (UT )", "Calendar Date (TDB)"),
            "UT calendar",
        ),
        (lambda raw: raw.replace("$$EOE", "missing"), r"\$\$SOE/\$\$EOE"),
        (
            lambda raw: raw.replace(
                "2444555.506944444, A.D. 1980-Nov-12 00:10:00.0000,",
                "2444555.506944444, bad-time,",
            ),
            "malformed Horizons vector",
        ),
        (
            lambda raw: raw.replace(
                "  1.409469114826718E+06,  4.921479654382071E+05,",
                "  nan,  4.921479654382071E+05,",
            ),
            "non-finite",
        ),
        (
            lambda raw: raw.replace(
                "A.D. 1980-Nov-12 00:10:00.0000",
                "A.D. 1980-Nov-12 00:00:00.0000",
            ),
            "strictly increasing",
        ),
    ],
)
def test_parse_rejects_malformed_or_wrong_contract(mutate, message: str) -> None:
    raw = mutate(FIXTURE.read_text(encoding="utf-8"))
    with pytest.raises(horizons.HorizonsError, match=message):
        horizons.parse_response(raw)


def test_fetch_caches_atomically_and_skips_existing_file(tmp_path: Path) -> None:
    raw = FIXTURE.read_text(encoding="utf-8")
    get = FakeGet([FakeResponse(raw)])

    path = horizons.fetch(
        START,
        START + timedelta(minutes=20),
        external_dir=tmp_path,
        request_get=get,
    )

    assert path.read_text(encoding="utf-8") == raw
    assert get.calls == [
        (
            horizons.HORIZONS_API_URL,
            horizons.request_params(START, START + timedelta(minutes=20)),
            horizons.REQUEST_TIMEOUT_SECONDS,
        )
    ]
    no_requests = FakeGet([])
    assert (
        horizons.fetch(
            START,
            START + timedelta(minutes=20),
            external_dir=tmp_path,
            request_get=no_requests,
        )
        == path
    )
    assert no_requests.calls == []


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (
            FakeResponse("", error=requests.HTTPError("503 unavailable")),
            "request failed",
        ),
        (FakeResponse("Horizons API error"), "invalid response"),
    ],
)
def test_fetch_surfaces_service_errors_without_caching(
    tmp_path: Path,
    response: FakeResponse,
    message: str,
) -> None:
    with pytest.raises(horizons.HorizonsError, match=message):
        horizons.fetch(
            START,
            START + timedelta(minutes=20),
            external_dir=tmp_path,
            request_get=FakeGet([response]),
        )
    assert not horizons.cache_path(tmp_path).exists()


def test_parse_and_load_replaces_series_and_marks_singleton(tmp_path: Path) -> None:
    connection = _connection(tmp_path, (START + timedelta(minutes=5),))
    horizons.setup_schema(connection)
    _cache_fixture(tmp_path)

    report = horizons.parse_and_load(connection=connection, external_dir=tmp_path)

    rows = connection.execute("SELECT * FROM horizons_state ORDER BY time").fetchall()
    assert len(rows) == 3
    assert rows[0]["time"] == START
    assert rows[0]["x_km"] == pytest.approx(1_419_169.577179103)
    assert report.checked_count == 1
    assert report.inside_count == 1
    assert report.out_of_range_count == 0
    assert db.completed_product_ids(connection, "horizons") == {""}
    interpolated, reason = db.horizons_state_at(
        START + timedelta(minutes=5), connection=connection
    )
    assert reason is None
    assert interpolated is not None
    assert interpolated[0] == pytest.approx(
        (1_419_169.577179103 + 1_409_469.114826718) / 2
    )


def test_reload_and_completion_are_atomic(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    connection = _connection(tmp_path, (START,))
    horizons.setup_schema(connection)
    connection.execute(
        "INSERT INTO horizons_state VALUES (?, 1, 2, 3, 4, 5, 6)",
        (START - timedelta(days=10),),
    )
    connection.commit()
    _cache_fixture(tmp_path)

    def fail_completion(*_args, **_kwargs):
        raise RuntimeError("completion failed")

    monkeypatch.setattr(horizons.db, "record_completion", fail_completion)
    with pytest.raises(RuntimeError, match="completion failed"):
        horizons.parse_and_load(connection=connection, external_dir=tmp_path)

    rows = connection.execute("SELECT * FROM horizons_state").fetchall()
    assert len(rows) == 1
    assert rows[0]["time"] == START - timedelta(days=10)
    assert not db.is_complete(connection, "horizons")


def test_coverage_reports_null_and_outside_counts_spans_and_logs(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    image_times = (
        START - timedelta(minutes=2),
        START,
        START + timedelta(minutes=7),
        START + timedelta(minutes=22),
        None,
    )
    connection = _connection(tmp_path, image_times)
    horizons.setup_schema(connection)
    _cache_fixture(tmp_path)
    with caplog.at_level(logging.WARNING, logger=horizons.__name__):
        report = horizons.parse_and_load(connection=connection, external_dir=tmp_path)

    assert report == horizons.CoverageReport(
        coverage_start=START,
        coverage_end=START + timedelta(minutes=20),
        checked_count=4,
        null_time_count=1,
        out_of_range_count=2,
        out_of_range_start=START - timedelta(minutes=2),
        out_of_range_end=START + timedelta(minutes=22),
    )
    assert report.inside_count == 2
    assert "1 image row(s) with NULL image_time" in caplog.text
    assert "excludes 2 image row(s)" in caplog.text
    assert (START - timedelta(minutes=2)).isoformat() in caplog.text
    assert (START + timedelta(minutes=22)).isoformat() in caplog.text
    assert db.is_complete(connection, "horizons")


def test_run_is_singleton_resumable_dirtyable_and_missing_cache_is_pending(
    tmp_path: Path,
) -> None:
    connection = _connection(tmp_path, (START + timedelta(minutes=10),))
    external_dir = tmp_path / "external"
    raw = FIXTURE.read_text(encoding="utf-8")
    get = FakeGet([FakeResponse(raw)])

    assert horizons.run(
        connection=connection,
        external_dir=external_dir,
        request_get=get,
    ) == ("",)
    assert db.is_complete(connection, "horizons")
    assert (
        horizons.run(
            connection=connection,
            external_dir=external_dir,
            request_get=FakeGet([]),
        )
        == ()
    )

    pipeline.mark_dirty("horizons", connection=connection)
    assert horizons.run(
        connection=connection,
        external_dir=external_dir,
        request_get=FakeGet([]),
    ) == ("",)

    horizons.cache_path(external_dir).unlink()
    refetch = FakeGet([FakeResponse(raw)])
    assert horizons.run(
        connection=connection,
        external_dir=external_dir,
        request_get=refetch,
    ) == ("",)
    assert len(refetch.calls) == 1


@pytest.mark.integration
def test_live_horizons_contract(tmp_path: Path) -> None:
    path = horizons.fetch(
        START,
        START + timedelta(minutes=20),
        external_dir=tmp_path,
    )
    vectors = horizons.parse_response(path.read_bytes())

    assert tuple(vector.time for vector in vectors) == (
        START,
        START + timedelta(minutes=10),
        START + timedelta(minutes=20),
    )
    assert vectors[0].x_km == pytest.approx(1_419_169.577179103)
    assert vectors[0].vx_km_s == pytest.approx(-16.16297783226819)
