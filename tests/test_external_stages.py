from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
import requests

from tests.fixture_factory import horizons_fixture, insert_metadata
from voyager_flyby import db, pipeline
from voyager_flyby.stages import horizons, opus

FIXTURES = Path(__file__).parent / "fixtures"


class Response:
    def __init__(self, *, payload=None, text="", url="https://example.test"):
        self._payload = payload
        self.text = text
        self.url = url

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


def test_opus_parse_and_load_recorded_response(connection):
    insert_metadata(connection, "A_GEOMED.IMG")
    target = opus.raw_path("A_GEOMED.IMG")
    target.parent.mkdir(parents=True)
    target.write_text(
        (FIXTURES / "opus_response.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    opus.load(connection, "A_GEOMED.IMG", target)
    row = connection.execute("SELECT * FROM opus_geometry").fetchone()
    assert row["phase_angle_deg"] == pytest.approx(42.5)
    assert row["sub_spacecraft_latitude_deg"] == pytest.approx(-3.5)
    assert row["sub_spacecraft_longitude_deg"] == pytest.approx(77.25)
    assert row["ring_intercept_distance_km"] == pytest.approx(123456)
    assert json.loads(row["opus_json"])["opus_id"] == "vg-iss-1-s-ca"


def test_opus_na_values_are_null():
    payload = json.loads(
        (FIXTURES / "opus_na_response.json").read_text(encoding="utf-8")
    )
    assert opus.parse_payload(payload) == (None, None, None, None)


def test_opus_fetch_searches_then_fetches_metadata(monkeypatch):
    responses = iter(
        [
            Response(payload={"page": [["vg-iss-1-s-ca"]]}),
            Response(payload={"Ring Geometry Constraints": {"phase1": "10"}}),
        ]
    )
    calls = []

    def get(url, **kwargs):
        calls.append((url, kwargs))
        return next(responses)

    monkeypatch.setattr(requests, "get", get)
    path = opus.fetch("A_GEOMED.IMG")
    assert path.is_file()
    assert json.loads(path.read_text())["opus_id"] == "vg-iss-1-s-ca"
    assert calls[0][1]["params"]["productid"] == "A"
    assert calls[1][0].endswith("/metadata/vg-iss-1-s-ca.json")
    assert opus.fetch("A_GEOMED.IMG") == path
    assert len(calls) == 2


def test_opus_completion_without_raw_file_is_pending(connection):
    insert_metadata(connection, "A_GEOMED.IMG")
    db.mark_complete(connection, "opus", "A_GEOMED.IMG")
    connection.commit()
    assert pipeline.pending_ids(connection, "opus", ["A_GEOMED.IMG"]) == [
        "A_GEOMED.IMG"
    ]


def test_horizons_parse_load_replace_and_interpolate(connection, caplog):
    insert_metadata(connection, "A.IMG", image_time=datetime(1980, 9, 1, tzinfo=UTC))
    target = horizons.raw_path()
    target.parent.mkdir(parents=True)
    target.write_text(horizons_fixture(), encoding="utf-8")
    horizons.setup(connection)
    connection.execute(
        "INSERT INTO horizons_state VALUES (?, 0, 0, 0, 0, 0, 0)",
        (datetime(1970, 1, 1, tzinfo=UTC),),
    )
    connection.commit()
    with caplog.at_level("WARNING"):
        horizons.load(connection, target)
    assert connection.execute("SELECT COUNT(*) FROM horizons_state").fetchone()[0] == 2
    assert "outside Horizons coverage" in caplog.text

    exact, reason = db.horizons_state_at(
        datetime(1980, 10, 1, 0, 0, tzinfo=UTC), connection
    )
    assert reason is None
    assert exact == (1, 2, 3, 4, 5, 6)
    middle, reason = db.horizons_state_at(
        datetime(1980, 10, 1, 0, 5, tzinfo=UTC), connection
    )
    assert reason is None
    assert middle == pytest.approx((6, 7, 8, 9, 10, 11))
    outside, reason = db.horizons_state_at(datetime(1980, 9, 1, tzinfo=UTC), connection)
    assert outside is None
    assert "outside" in reason


def test_horizons_rejects_bad_data_and_naive_interpolation(connection):
    with pytest.raises(ValueError, match="sentinels"):
        horizons.parse_text("not a vector table")
    state, reason = db.horizons_state_at(datetime(1980, 1, 1), connection)
    assert state is None
    assert "timezone-aware" in reason


def test_horizons_fetch_parameters(connection, monkeypatch):
    insert_metadata(connection, "A.IMG")
    calls = []

    def get(url, **kwargs):
        calls.append((url, kwargs))
        return Response(text=horizons_fixture())

    monkeypatch.setattr(requests, "get", get)
    path = horizons.fetch(connection)
    assert path.read_text(encoding="utf-8") == horizons_fixture()
    parameters = calls[0][1]["params"]
    assert parameters["COMMAND"] == "'-31'"
    assert parameters["CENTER"] == "'500@6'"
    assert parameters["STEP_SIZE"] == "'10 m'"
    horizons.fetch(connection)
    assert len(calls) == 1


@pytest.mark.integration
def test_live_opus_request():
    path = opus.fetch("C3252321_GEOMED.IMG")
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["opus_id"]
    assert any(value is not None for value in opus.parse_payload(payload))


@pytest.mark.integration
def test_live_horizons_request():
    response = requests.get(
        horizons.API_URL,
        params={
            "format": "text",
            "COMMAND": "'-31'",
            "CENTER": "'500@6'",
            "EPHEM_TYPE": "VECTORS",
            "START_TIME": "'1980-10-01'",
            "STOP_TIME": "'1980-10-01 00:20'",
            "STEP_SIZE": "'10 m'",
            "CSV_FORMAT": "YES",
        },
        timeout=30,
    )
    response.raise_for_status()
    assert "$$SOE" in response.text
