"""Unit tests for io/pvl.py."""

from voyager_flyby.io.pvl import normalize_value, parse_pvl


def test_sentinels_to_none():
    for s in ("UNK", "UNKNOWN", "N/A", "NULL", "unk", '"UNK"', "  Unknown  "):
        assert normalize_value(s) is None


def test_absent_keyword():
    pvl = parse_pvl('PRODUCT_ID = "C1_GEOMED.IMG"\nEND\n')
    assert pvl.get("IMAGE_TIME") is None
    assert "IMAGE_TIME" not in pvl or pvl["IMAGE_TIME"] is None


def test_sentinel_substring_not_nulled():
    pvl = parse_pvl('TARGET_NAME = "UNKNOWN_MOON"\nEND\n')
    assert pvl["TARGET_NAME"] == "UNKNOWN_MOON"


def test_quoted_and_units():
    pvl = parse_pvl(
        """
PRODUCT_ID = "C2783018_GEOMED.IMG"
EXPOSURE_DURATION = 15.360 <SECOND>
IMAGE_TIME = "UNK"
INSTRUMENT_NAME = "IMAGING SCIENCE SUBSYSTEM - NARROW ANGLE"
END
"""
    )
    assert pvl["PRODUCT_ID"] == "C2783018_GEOMED.IMG"
    assert pvl["EXPOSURE_DURATION"] == 15.36
    assert pvl["IMAGE_TIME"] is None
    assert "NARROW ANGLE" in pvl["INSTRUMENT_NAME"]


def test_bare_unk():
    pvl = parse_pvl("IMAGE_TIME = UNK\nEND\n")
    assert pvl["IMAGE_TIME"] is None


def test_integer_and_float():
    assert normalize_value("42") == 42
    assert normalize_value("3.14") == 3.14
