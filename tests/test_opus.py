"""OPUS parse-and-load tests."""

import json

import pytest

from voyager_flyby.stages.opus import parse_opus_payload
from voyager_flyby.stages.opus import run as run_opus

SAMPLE = {
    "phase1": 12.5,
    "sub_observer_planetographic_latitude1": -3.2,
    "sub_observer_iau_longitude1": 140.1,
    "ring_center_distance": 999999.0,
}


def test_parse_flat():
    fields = parse_opus_payload(SAMPLE)
    assert fields["phase_angle_deg"] == 12.5
    assert fields["sub_spacecraft_latitude_deg"] == -3.2
    assert fields["ring_intercept_distance_km"] == 999999.0


def test_parse_wrapped():
    payload = {"data": [{"C1": SAMPLE}]}
    fields = parse_opus_payload(payload)
    assert fields["phase_angle_deg"] == 12.5


def test_load_from_file(mem_db, tmp_dirs):
    mem_db.execute(
        "INSERT INTO image_metadata (product_id, instrument_name) VALUES ('P1.IMG', 'NA')"
    )
    mem_db.commit()
    path = tmp_dirs["external"] / "opus" / "P1.IMG.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(SAMPLE), encoding="utf-8")
    result = run_opus(mem_db, external_dir=tmp_dirs["external"], fetch=False)
    assert result["loaded"] == 1
    row = mem_db.execute("SELECT * FROM opus_geometry WHERE product_id = 'P1.IMG'").fetchone()
    assert row["phase_angle_deg"] == 12.5


@pytest.mark.integration
def test_live_opus_fetch():
    import requests

    from voyager_flyby.stages.opus import fetch_opus_json

    # A known Voyager product id form; may return empty data but should HTTP 200
    data = fetch_opus_json("C3473306_GEOMED.IMG", session=requests.Session())
    assert data is not None
