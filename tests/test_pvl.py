import json
from datetime import UTC, datetime

from conftest import fixture_bytes

from voyager_flyby.io import pvl


def test_parse_real_dark_label():
    label = pvl.parse_label(fixture_bytes("real_geomed_dark.lbl"))
    assert label["PRODUCT_ID"] == "C2783018_GEOMED.IMG"
    assert label["INSTRUMENT_NAME"] == "IMAGING SCIENCE SUBSYSTEM - NARROW ANGLE"
    assert label["TARGET_NAME"] == "DARK"
    assert label["IMAGE_TIME"] == "UNK"  # left as a string; callers treat as unknown
    assert label["EXPOSURE_DURATION"] == 15.36  # unit <SECOND> stripped
    assert label["GAIN_MODE_ID"] == "LOW"
    # nested OBJECT blocks become plain dicts
    assert label["IMAGE"]["LINES"] == 1000
    assert label["IMAGE"]["LINE_SAMPLES"] == 1000


def test_parse_real_dated_label():
    label = pvl.parse_label(fixture_bytes("real_geomed_dated.lbl"))
    t = label["IMAGE_TIME"]
    assert isinstance(t, datetime)
    assert t.tzinfo is not None
    assert t == datetime(1980, 8, 23, 12, 2, 10, tzinfo=UTC)


def test_parse_accepts_str_input():
    label = pvl.parse_label('A = 1\nB = "two"\nEND\n')
    assert label == {"A": 1, "B": "two"}


def test_sequences_become_lists():
    label = pvl.parse_label('A = ("x.IMG", 2)\nEND\n')
    assert label["A"] == ["x.IMG", 2]


def test_to_json_round_trips_real_label():
    label = pvl.parse_label(fixture_bytes("real_geomed_dark.lbl"))
    parsed = json.loads(pvl.to_json(label))
    assert parsed["PRODUCT_ID"] == "C2783018_GEOMED.IMG"
    assert parsed["EXPOSURE_DURATION"] == 15.36
    dated = pvl.parse_label(fixture_bytes("real_geomed_dated.lbl"))
    parsed = json.loads(pvl.to_json(dated))
    assert parsed["IMAGE_TIME"] == "1980-08-23T12:02:10+00:00"
