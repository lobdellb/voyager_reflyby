import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from voyager_flyby.io.pvl import (
    PVLParseError,
    get_datetime,
    get_number,
    get_quantity,
    get_text,
    get_value,
    is_unknown,
    parse_label,
    parse_numeric,
    parse_timestamp,
)

FIXTURE = Path(__file__).parent / "fixtures" / "pvl" / "representative.lbl"


def test_parse_label_preserves_flat_nested_and_sequence_values() -> None:
    label = parse_label(FIXTURE.read_bytes())

    assert label["PDS_VERSION_ID"] == "PDS3"
    assert label["PRODUCT_ID"] == "C1636936_GEOMED"
    assert label["FILTER_NAME"] == ["CLEAR", "GREEN"]
    assert label["TELEMETRY"] == {"SCAN_MODE_ID": "3:1"}
    assert label["IMAGE"] == {
        "LINES": 1000,
        "LINE_SAMPLES": 1000,
        "SAMPLE_BITS": 16,
    }
    assert label["EXPOSURE_DURATION"] == {"value": 0.96, "units": "SECONDS"}
    assert json.loads(json.dumps(label)) == label


def test_safe_lookup_handles_flat_nested_and_absent_values() -> None:
    label = parse_label(FIXTURE.read_text())

    assert get_text(label, "TARGET_NAME") == "SATURN"
    assert get_value(label, "IMAGE", "LINES") == 1000
    assert get_value(label, "IMAGE", "MISSING") is None
    assert get_value(label, "MISSING", "ANYTHING") is None
    assert get_text(label, "MISSING") is None


@pytest.mark.parametrize(
    ("sentinel", "spelling"),
    [
        ("UNK", "uNk"),
        ("UNKNOWN", "UnKnOwN"),
        ("N/A", "n/A"),
        ("NULL", "NuLl"),
    ],
)
@pytest.mark.parametrize("quoted", [False, True])
def test_every_unknown_sentinel_normalizes_exactly(
    sentinel: str, spelling: str, *, quoted: bool
) -> None:
    del sentinel  # The parameter documents coverage of the configured spellings.
    encoded = f'"{spelling}"' if quoted else spelling
    label = parse_label(f"VALUE = {encoded}\nEND\n")

    assert label["VALUE"] == spelling
    assert get_value(label, "VALUE") is None
    assert is_unknown(f'  "{spelling}"  ')


@pytest.mark.parametrize(
    "value", ["UNKNOWN_MOON", "NULLIFY", "PUNK", "N/A_RING", "not unknown"]
)
def test_sentinel_substrings_remain_legitimate_values(value: str) -> None:
    label = parse_label(f'VALUE = "{value}"\nEND\n')

    assert get_text(label, "VALUE") == value
    assert not is_unknown(value)


def test_timestamp_parsing_accepts_quoted_bare_ordinal_and_offsets() -> None:
    label = parse_label(
        'QUOTED = "1980-11-12T23:46:30.123Z"\n'
        "BARE = 1980-317T23:46:30Z\n"
        'OFFSET = "1980-11-13T01:46:30+02:00"\n'
        "END\n"
    )
    expected = datetime(1980, 11, 12, 23, 46, 30, tzinfo=UTC)

    assert get_datetime(label, "QUOTED") == expected.replace(microsecond=123000)
    assert get_datetime(label, "BARE") == expected
    assert get_datetime(label, "OFFSET") == expected
    assert parse_timestamp(datetime(1980, 11, 12, 23, 46, 30)) == expected


def test_timestamp_unknown_and_absent_are_none() -> None:
    label = parse_label('IMAGE_TIME = "uNk"\nEND\n')

    assert get_datetime(label, "IMAGE_TIME") is None
    assert get_datetime(label, "START_TIME") is None
    assert parse_timestamp("NULL") is None


def test_numeric_value_and_units_are_extracted() -> None:
    label = parse_label(
        "EXPOSURE_DURATION = 0.960000 <SECONDS>\n"
        "LINES = 1000\n"
        'QUOTED_NUMBER = "2.5"\n'
        "END\n"
    )

    assert get_number(label, "EXPOSURE_DURATION") == pytest.approx(0.96)
    assert get_quantity(label, "EXPOSURE_DURATION") == (0.96, "SECONDS")
    assert get_number(label, "LINES") == 1000.0
    assert get_quantity(label, "LINES") == (1000.0, None)
    assert get_number(label, "QUOTED_NUMBER") == 2.5
    assert parse_numeric("1.25E+2 <METERS>") == 125.0


@pytest.mark.parametrize("sentinel", ["UNK", '"unknown"', "n/A", "NULL"])
def test_numeric_unknowns_are_none(sentinel: str) -> None:
    assert parse_numeric(sentinel) is None


def test_repeated_keywords_are_preserved_in_source_order() -> None:
    label = parse_label('NOTE = "first"\nNOTE = "second"\nEND\n')

    assert label == {"NOTE": ["first", "second"]}


@pytest.mark.parametrize(
    "text", ['PRODUCT_ID = "unterminated\nEND\n', "PRODUCT_ID =\nEND\n"]
)
def test_malformed_label_raises_contextual_parse_error(text: str) -> None:
    with pytest.raises(PVLParseError, match="invalid PVL label"):
        parse_label(text)


@pytest.mark.parametrize(
    ("function", "value", "message"),
    [
        (parse_timestamp, "yesterday", "invalid value timestamp"),
        (parse_numeric, "three", "invalid value numeric value"),
        (parse_numeric, True, "invalid value numeric value"),
    ],
)
def test_malformed_typed_values_raise(
    function: object, value: object, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        function(value)  # type: ignore[operator]


def test_lookup_and_text_type_errors_are_explicit() -> None:
    label = parse_label("LINES = 1000\nEND\n")

    with pytest.raises(ValueError, match="at least one"):
        get_value(label)
    with pytest.raises(TypeError, match="LINES is not text"):
        get_text(label, "LINES")
