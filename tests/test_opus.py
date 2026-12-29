import json

import pytest
from conftest import fixture_text

from voyager_flyby import db
from voyager_flyby.stages.ingest import SCHEMA as METADATA_SCHEMA
from voyager_flyby.stages.opus import OpusStage, opus_id_for, parse_response


def _pvl_json(host="VOYAGER 1", phase="SATURN ENCOUNTER"):
    return json.dumps({"INSTRUMENT_HOST_NAME": host, "MISSION_PHASE_NAME": phase})


def test_opus_id_for():
    assert opus_id_for("C3250013_GEOMED", _pvl_json()) == "vg-iss-1-s-c3250013"
    assert (
        opus_id_for("C1234567_GEOMED", _pvl_json("VOYAGER 2", "JUPITER ENCOUNTER"))
        == "vg-iss-2-j-c1234567"
    )


def test_opus_id_for_rejects_unknown_host():
    with pytest.raises(ValueError, match="INSTRUMENT_HOST_NAME"):
        opus_id_for("C1_GEOMED", json.dumps({"INSTRUMENT_HOST_NAME": "CASSINI"}))


def test_parse_saturn_response():
    fields = parse_response(fixture_text("opus_response_saturn.json"))
    assert fields["phase_angle_deg"] == pytest.approx(14.84)
    assert fields["sub_spacecraft_latitude_deg"] == pytest.approx(11.071)
    assert fields["sub_spacecraft_longitude_deg"] == pytest.approx(144.496)
    assert fields["ring_intercept_distance_km"] == pytest.approx(1.077e8)


def test_phase_angle_is_the_disc_centre_not_a_footprint_bound():
    """KI-1: OPUS reports ranges, where ...1/...2 are the low/high bounds of a
    range over the image footprint -- not a value and a spare. The fixture has
    phase1=14.812, phase2=14.867 and centerphaseangle1=14.84, so the value we
    store must be the centre and must sit strictly inside the bounds."""
    fields = parse_response(fixture_text("opus_response_saturn.json"))
    assert 14.812 < fields["phase_angle_deg"] < 14.867


def test_parse_dark_response_yields_nulls():
    fields = parse_response(fixture_text("opus_response_dark.json"))
    assert all(v is None for v in fields.values())


def test_load_from_existing_raw_files(conn, tmp_path):
    """With raw JSON already on disk, the stage loads without any network access."""
    conn.execute(METADATA_SCHEMA)
    conn.execute(
        "INSERT INTO image_metadata (product_id, pvl_json) VALUES (?, ?)",
        ("C3250013_GEOMED", _pvl_json()),
    )
    conn.commit()
    stage = OpusStage(external_dir=tmp_path)
    stage.raw_dir.mkdir(parents=True)
    stage.raw_path("C3250013_GEOMED").write_text(fixture_text("opus_response_saturn.json"))

    stage.run(conn)
    row = conn.execute("SELECT * FROM opus_geometry").fetchone()
    assert row["product_id"] == "C3250013_GEOMED"
    assert row["phase_angle_deg"] == pytest.approx(14.84)
    assert json.loads(row["opus_json"])  # full response preserved
    assert db.done_ids(conn, "opus") == {"C3250013_GEOMED"}


def test_missing_raw_file_overrides_done(conn, tmp_path):
    """A done product whose raw JSON vanished must be treated as pending again."""
    conn.execute(METADATA_SCHEMA)
    conn.execute(
        "INSERT INTO image_metadata (product_id, pvl_json) VALUES (?, ?)",
        ("C3250013_GEOMED", _pvl_json()),
    )
    db.mark_done(conn, "opus", "C3250013_GEOMED")
    conn.commit()
    stage = OpusStage(external_dir=tmp_path)
    stage.raw_dir.mkdir(parents=True)

    calls = []
    stage._fetch = lambda session, pid, pvl_json, raw_file: (
        calls.append(pid),
        raw_file.write_text(fixture_text("opus_response_saturn.json")),
    )
    stage.run(conn)
    assert calls == ["C3250013_GEOMED"]  # re-fetched despite the done row


@pytest.mark.integration
def test_live_fetch_matches_field_map(conn, tmp_path):
    conn.execute(METADATA_SCHEMA)
    conn.execute(
        "INSERT INTO image_metadata (product_id, pvl_json) VALUES (?, ?)",
        ("C3250013_GEOMED", _pvl_json()),
    )
    conn.commit()
    stage = OpusStage(external_dir=tmp_path)
    stage.run(conn)
    row = conn.execute("SELECT * FROM opus_geometry").fetchone()
    assert row["phase_angle_deg"] is not None
    assert row["ring_intercept_distance_km"] is not None
