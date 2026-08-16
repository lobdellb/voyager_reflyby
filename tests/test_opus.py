from __future__ import annotations

import json
from pathlib import Path

import pytest
import requests

from voyager_flyby import config
from voyager_flyby.db import connect
from voyager_flyby.pipeline import RunStats
from voyager_flyby.stages.ingest import ensure_schema
from voyager_flyby.stages.opus import OpusStage, parse_geometry

FIXTURE = Path(__file__).parent / "fixtures/opus_response.json"


class FakeResponse:
    def __init__(self, payload: dict, *, status_error: Exception | None = None):
        self.payload = payload
        self.text = json.dumps(payload)
        self.status_error = status_error

    def raise_for_status(self) -> None:
        if self.status_error is not None:
            raise self.status_error

    def json(self) -> dict:
        return self.payload


class FakeSession:
    def __init__(self, response: FakeResponse | Exception):
        self.response = response
        self.calls: list[tuple[str, dict, int]] = []

    def get(self, url: str, *, params: dict, timeout: int):
        self.calls.append((url, params, timeout))
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


def _connection_with_product(product_id: str = "C3473306_GEOMED.IMG"):
    connection = connect(":memory:")
    ensure_schema(connection)
    connection.execute(
        """
        INSERT INTO image_metadata(product_id, instrument_name, pvl_json)
        VALUES (?, ?, '{}')
        """,
        (product_id, config.INSTRUMENT_NA),
    )
    connection.commit()
    return connection


def test_parse_opus_fixture() -> None:
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))

    assert parse_geometry(payload) == (
        13.177,
        9.801,
        13.172,
        9714767.288,
    )


def test_opus_fetch_load_and_resume(tmp_path: Path) -> None:
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    session = FakeSession(FakeResponse(payload))
    connection = _connection_with_product()
    stage = OpusStage(
        external_dir=tmp_path,
        session=session,  # type: ignore[arg-type]
    )

    first = stage.run(connection)
    second = stage.run(connection)

    row = connection.execute("SELECT * FROM opus_geometry").fetchone()
    assert first == RunStats(processed=1, skipped=0)
    assert second == RunStats(processed=0, skipped=1)
    assert row["phase_angle_deg"] == 13.177
    assert row["sub_spacecraft_latitude_deg"] == 9.801
    assert len(session.calls) == 1
    _, params, timeout = session.calls[0]
    assert params["productid"] == "C3473306"
    assert params["qtype-productid"] == "begins"
    assert timeout == config.HTTP_TIMEOUT_SECONDS
    assert (tmp_path / "opus/C3473306_GEOMED.IMG.json").is_file()


def test_missing_raw_file_overrides_done_state(tmp_path: Path) -> None:
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    session = FakeSession(FakeResponse(payload))
    connection = _connection_with_product()
    stage = OpusStage(
        external_dir=tmp_path,
        session=session,  # type: ignore[arg-type]
    )
    stage.run(connection)
    stage.raw_path("C3473306_GEOMED.IMG").unlink()

    stats = stage.run(connection)

    assert stats == RunStats(processed=1, skipped=0)
    assert len(session.calls) == 2


def test_opus_no_match_marks_complete_without_geometry(tmp_path: Path) -> None:
    payload = {
        "start_obs": 1,
        "limit": 2,
        "count": 0,
        "available": 0,
        "page": [],
    }
    connection = _connection_with_product("UNKNOWN_GEOMED.IMG")
    stage = OpusStage(
        external_dir=tmp_path,
        session=FakeSession(FakeResponse(payload)),  # type: ignore[arg-type]
    )

    stage.run(connection)

    assert connection.execute("SELECT COUNT(*) FROM opus_geometry").fetchone()[0] == 0
    assert (
        connection.execute(
            "SELECT COUNT(*) FROM pipeline_state WHERE stage = 'opus'"
        ).fetchone()[0]
        == 1
    )


def test_opus_http_errors_are_retried(tmp_path: Path) -> None:
    session = FakeSession(requests.ConnectionError("offline"))
    stage = OpusStage(
        external_dir=tmp_path,
        session=session,  # type: ignore[arg-type]
        retries=2,
    )

    with pytest.raises(requests.ConnectionError, match="offline"):
        stage.run(_connection_with_product())

    assert len(session.calls) == 2


@pytest.mark.integration
def test_live_opus_mapping() -> None:
    payload, _raw = OpusStage()._fetch("C3473306_GEOMED.IMG")

    assert parse_geometry(payload) == pytest.approx(
        (13.177, 9.801, 13.172, 9714767.288)
    )
