from __future__ import annotations

from datetime import UTC, datetime

import pytest

from voyager_flyby.io.pvl import (
    PVLError,
    normalize_unknown,
    parse_datetime,
    parse_float,
    parse_label,
)


@pytest.mark.parametrize("sentinel", ["UNK", "unknown", "N/A", "null"])
@pytest.mark.parametrize("wrapper", ["{}", "'{}'", '"{}"', "  {}  "])
def test_unknown_sentinels_are_exact_case_insensitive_matches(sentinel, wrapper):
    assert normalize_unknown(wrapper.format(sentinel)) is None


def test_unknown_substring_is_not_normalized():
    assert normalize_unknown("UNKNOWN_MOON") == "UNKNOWN_MOON"


def test_parse_label_preserves_raw_unknown_and_optional_absence():
    parsed = parse_label(
        """
        PDS_VERSION_ID = PDS3
        PRODUCT_ID = "EXAMPLE_GEOMED"
        INSTRUMENT_NAME = "CAMERA"
        IMAGE_TIME = "UNK"
        END
        """
    )
    assert parsed.raw["IMAGE_TIME"] == "UNK"
    assert parsed.optional("IMAGE_TIME") is None
    assert parsed.optional("TARGET_NAME") is None
    assert '"UNK"' in parsed.json()


def test_required_field_rejects_absent_and_unknown():
    absent = parse_label("PDS_VERSION_ID = PDS3\nEND\n")
    unknown = parse_label('PRODUCT_ID = "NULL"\nEND\n')
    with pytest.raises(PVLError, match="PRODUCT_ID"):
        absent.required("PRODUCT_ID")
    with pytest.raises(PVLError, match="PRODUCT_ID"):
        unknown.required("PRODUCT_ID")


def test_typed_values_parse_only_when_present():
    assert parse_datetime("UNK") is None
    assert parse_float("N/A", field="EXPOSURE_DURATION") is None
    assert parse_datetime("1980-319T01:58:11Z") == datetime(
        1980, 11, 14, 1, 58, 11, tzinfo=UTC
    )
    assert parse_float("1.25", field="EXPOSURE_DURATION") == 1.25


def test_unit_bearing_quantity_keeps_units_and_parses_numeric_value():
    parsed = parse_label("EXPOSURE_DURATION = 1.5 <SECOND>\nEND\n")
    assert parsed.raw["EXPOSURE_DURATION"] == {
        "value": 1.5,
        "units": "SECOND",
    }
    assert (
        parse_float(
            parsed.optional("EXPOSURE_DURATION"),
            field="EXPOSURE_DURATION",
        )
        == 1.5
    )


def test_invalid_present_typed_values_raise():
    with pytest.raises(PVLError, match="invalid IMAGE_TIME"):
        parse_datetime("yesterday")
    with pytest.raises(PVLError, match="invalid EXPOSURE_DURATION"):
        parse_float("many", field="EXPOSURE_DURATION")
