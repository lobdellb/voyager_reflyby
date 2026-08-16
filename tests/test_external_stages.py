from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from tests.conftest import insert_metadata
from voyager_flyby import config
from voyager_flyby.db import connect, is_complete, record_completion
from voyager_flyby.stages import horizons, opus

FIXTURES = Path(__file__).parent / "fixtures"


def test_opus_id_mapping() -> None:
    assert opus.opus_id("C3473306_GEOMED.IMG") == "vg-iss-1-s-c3473306"
    with pytest.raises(ValueError, match="derive"):
        opus.opus_id("unexpected")


def test_opus_fixture_mapping() -> None:
    values = opus.parse_response((FIXTURES / "opus_metadata.json").read_bytes())
    assert values[:4] == (13.177, 9.801, 13.172, 9714767.288)
    retained = json.loads(values[4])
    assert retained["PDS Constraints"]["opusid"] == "vg-iss-1-s-c3473306"


def test_opus_fetch_cache_and_resume(
    isolated_paths: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connection = connect()
    insert_metadata(connection, "C3473306_GEOMED.IMG")
    connection.close()
    raw = (FIXTURES / "opus_metadata.json").read_bytes()
    calls = []

    def download(product_id: str) -> bytes:
        calls.append(product_id)
        return raw

    monkeypatch.setattr(opus, "_download", download)
    assert opus.run() == 1
    assert calls == ["C3473306_GEOMED.IMG"]
    assert opus.run() == 0

    connection = connect()
    row = connection.execute("SELECT * FROM opus_geometry").fetchone()
    assert row["phase_angle_deg"] == 13.177
    raw_path = Path(config.EXTERNAL_DIR) / "opus" / "C3473306_GEOMED.IMG.json"
    assert raw_path.is_file()


def test_missing_opus_artifact_clears_stale_state_before_retry(
    isolated_paths: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connection = connect()
    insert_metadata(connection, "C3473306_GEOMED.IMG")
    record_completion(connection, "opus", "C3473306_GEOMED.IMG")
    connection.commit()
    connection.close()
    monkeypatch.setattr(opus, "_download", lambda _product_id: b"not json")
    with pytest.raises(ValueError, match="invalid OPUS JSON"):
        opus.run()
    connection = connect()
    assert not is_complete(connection, "opus", "C3473306_GEOMED.IMG")


def test_horizons_fixture_mapping() -> None:
    rows = horizons.parse_response((FIXTURES / "horizons_state.txt").read_bytes())
    assert len(rows) == 2
    assert rows[0] == (
        datetime(1980, 11, 1, tzinfo=UTC),
        100,
        200,
        300,
        1,
        2,
        3,
    )


def test_horizons_request_and_stage(
    isolated_paths: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connection = connect()
    timestamp = datetime(1980, 11, 1, tzinfo=UTC)
    insert_metadata(connection, "TIMED", image_time=timestamp)
    insert_metadata(connection, "UNTIMED", image_time=None)
    start, stop = horizons.metadata_bounds(connection)
    assert start == timestamp - timedelta(days=1)
    assert stop == timestamp + timedelta(days=1)
    url = horizons.request_url(start, stop)
    assert "COMMAND=%27-31%27" in url
    assert "CENTER=%27500%406%27" in url
    connection.close()

    raw = (FIXTURES / "horizons_state.txt").read_bytes()
    calls = []

    def download(actual_start, actual_stop) -> bytes:
        calls.append((actual_start, actual_stop))
        return raw

    monkeypatch.setattr(horizons, "_download", download)
    assert horizons.run() == 1
    assert len(calls) == 1
    assert horizons.run() == 0
    connection = connect()
    assert (
        connection.execute("SELECT COUNT(*) AS count FROM horizons_state").fetchone()[
            "count"
        ]
        == 2
    )
    assert horizons.log_coverage(connection) == (1, 0)


def test_horizons_error_response() -> None:
    with pytest.raises(ValueError, match="no vector table"):
        horizons.parse_response("INPUT ERROR")


@pytest.mark.integration
def test_live_opus_response() -> None:
    values = opus.parse_response(opus._download("C3473306_GEOMED.IMG"))
    assert values[0] is not None


@pytest.mark.integration
def test_live_horizons_response() -> None:
    start = datetime(1980, 11, 1, tzinfo=UTC)
    rows = horizons.parse_response(
        horizons._download(start, start + timedelta(minutes=20))
    )
    assert len(rows) >= 2
