from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from voyager_flyby import config, db
from voyager_flyby.stages import horizons, ingest, opus

FIXTURES = Path(__file__).parent / "fixtures"


class FakeResponse:
    def __init__(self, *, payload=None, text=None):
        self._payload = payload
        self.text = text if text is not None else json.dumps(payload)

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.response


def _insert_metadata(connection, product_id, image_time):
    connection.execute(
        """
        INSERT INTO image_metadata(
            product_id, instrument_name, image_time, pvl_json
        ) VALUES (?, ?, ?, ?)
        """,
        (
            product_id,
            config.INSTRUMENT_NA,
            image_time,
            '{"MISSION_PHASE_NAME": "SATURN ENCOUNTER"}',
        ),
    )
    connection.commit()


def test_opus_id_and_parse_load(tmp_path):
    assert opus.opus_id("C3473306_GEOMED") == "vg-iss-1-s-c3473306"
    assert opus.opus_id("C1500055_GEOMED.IMG", system_code="j") == "vg-iss-1-j-c1500055"
    assert opus.planet_code('{"MISSION_PHASE_NAME": "JUPITER ENCOUNTER"}') == "j"
    connection = db.connect(tmp_path / "cache.sqlite")
    opus.setup(connection)
    with connection:
        opus.parse_and_load(
            connection,
            "C3473306_GEOMED",
            FIXTURES / "opus_metadata.json",
        )
    row = connection.execute("SELECT * FROM opus_geometry").fetchone()
    assert row["phase_angle_deg"] == pytest.approx(12.827)
    assert row["sub_spacecraft_latitude_deg"] == pytest.approx(9.801)
    assert row["sub_spacecraft_longitude_deg"] == pytest.approx(13.172)
    assert row["ring_intercept_distance_km"] == pytest.approx(9352811.011)
    assert json.loads(row["opus_json"])["Ring Geometry Constraints"]


def test_opus_fetch_and_resume_with_missing_raw_recovery(tmp_path):
    payload = json.loads((FIXTURES / "opus_metadata.json").read_text())
    session = FakeSession(FakeResponse(payload=payload))
    database = tmp_path / "cache.sqlite"
    external = tmp_path / "external"
    connection = db.connect(database)
    ingest.setup(connection)
    _insert_metadata(connection, "C3473306_GEOMED", datetime(1980, 11, 1, tzinfo=UTC))
    opus.run(db_path=database, external_dir=external, session=session)
    assert len(session.calls) == 1
    assert session.calls[0][0].endswith("vg-iss-1-s-c3473306.json")
    opus.run(db_path=database, external_dir=external, session=session)
    assert len(session.calls) == 1
    opus.raw_path("C3473306_GEOMED", external).unlink()
    opus.run(db_path=database, external_dir=external, session=session)
    assert len(session.calls) == 2


def test_opus_invalid_numeric_field_is_contextual(tmp_path):
    payload = json.loads((FIXTURES / "opus_metadata.json").read_text())
    payload["Saturn Surface Geometry Constraints"]["SURFACEGEOsaturn_phase1"] = "bad"
    source = tmp_path / "bad.json"
    source.write_text(json.dumps(payload))
    connection = db.connect(tmp_path / "cache.sqlite")
    opus.setup(connection)
    with pytest.raises(ValueError, match="SURFACEGEOsaturn_phase1"):
        opus.parse_and_load(connection, "P1", source)


def test_opus_planet_code_rejects_unknown_phase():
    with pytest.raises(ValueError, match="cannot derive"):
        opus.planet_code('{"MISSION_PHASE_NAME": "CRUISE"}')


def test_horizons_parse_load_and_interpolate(tmp_path):
    content = (FIXTURES / "horizons_state.txt").read_text()
    vectors = horizons.parse_vectors(content)
    assert len(vectors) == 2
    assert vectors[0][0] == datetime(1980, 11, 1, tzinfo=UTC)
    connection = db.connect(tmp_path / "cache.sqlite")
    horizons.setup(connection)
    with connection:
        assert horizons.parse_and_load(connection, FIXTURES / "horizons_state.txt") == 2
    state, reason = db.horizons_state_at(
        datetime(1980, 11, 1, 0, 5, tzinfo=UTC),
        connection=connection,
    )
    assert reason is None
    assert state == pytest.approx((130, 230, 330, 2.5, 3.5, 4.5))


def test_horizons_parses_multiple_vector_blocks():
    content = (FIXTURES / "horizons_state.txt").read_text()
    vectors = horizons.parse_vectors(f"{content}\n{content}")
    assert len(vectors) == 4


def test_horizons_splits_large_requests(monkeypatch):
    monkeypatch.setattr(config, "HORIZONS_MAX_ROWS_PER_REQUEST", 3)
    start = datetime(1980, 1, 1, tzinfo=UTC)
    stop = start + timedelta(minutes=50)
    assert horizons.request_intervals(start, stop) == [
        (start, start + timedelta(minutes=20)),
        (
            start + timedelta(minutes=30),
            start + timedelta(minutes=50),
        ),
    ]


@pytest.mark.parametrize(
    "content, message",
    [
        ("no markers", r"missing \$\$SOE"),
        ("$$SOE\n$$EOE", "empty"),
        ("$$SOE\nbad,row\n$$EOE", "malformed"),
    ],
)
def test_horizons_malformed_responses(content, message):
    with pytest.raises(ValueError, match=message):
        horizons.parse_vectors(content)


def test_horizons_fetch_parameters_and_stage_scope(tmp_path, caplog):
    content = (FIXTURES / "horizons_state.txt").read_text()
    session = FakeSession(FakeResponse(text=content))
    database = tmp_path / "cache.sqlite"
    external = tmp_path / "external"
    connection = db.connect(database)
    ingest.setup(connection)
    _insert_metadata(connection, "TIMED", datetime(1980, 11, 1, tzinfo=UTC))
    _insert_metadata(connection, "UNTIMED", None)
    horizons.run(db_path=database, external_dir=external, session=session)
    assert len(session.calls) == 1
    _, kwargs = session.calls[0]
    assert kwargs["params"]["COMMAND"] == "'-31'"
    assert kwargs["params"]["CENTER"] == "'500@6'"
    assert kwargs["params"]["STEP_SIZE"] == "'10 m'"
    assert db.completed_product_ids(connection, "horizons") == {""}
    assert "null timestamps" in caplog.text
    horizons.run(db_path=database, external_dir=external, session=session)
    assert len(session.calls) == 1


def test_horizons_requires_a_timestamp(tmp_path):
    connection = db.connect(tmp_path / "cache.sqlite")
    ingest.setup(connection)
    _insert_metadata(connection, "UNTIMED", None)
    with pytest.raises(ValueError, match="no non-null image times"):
        horizons.image_time_range(connection)
