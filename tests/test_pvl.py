from datetime import UTC, datetime

import pytest

from voyager_flyby.io.pvl import (
    PvlError,
    optional_datetime,
    optional_float,
    optional_string,
    parse_label,
    required_string,
)


@pytest.mark.parametrize("sentinel", ["UNK", '"unknown"', "n/A", "'Null'"])
def test_unknown_sentinels_normalize_exactly(sentinel: str) -> None:
    label = parse_label(f"TARGET_NAME = {sentinel}\nEND")

    assert optional_string(label, "TARGET_NAME") is None


def test_absent_value_is_none_but_substring_is_preserved() -> None:
    label = parse_label('TARGET_NAME = "UNKNOWN_MOON"\nEND')

    assert optional_string(label, "TARGET_NAME") == "UNKNOWN_MOON"
    assert optional_string(label, "IMAGE_TIME") is None


def test_typed_values_and_raw_json_are_preserved() -> None:
    label = parse_label(
        """
        PRODUCT_ID = "P1.IMG"
        IMAGE_TIME = 1980-11-12T12:34:56
        EXPOSURE_DURATION = 1.5 <SECOND>
        UNKNOWN_FIELD = "UNK"
        OBJECT = IMAGE
          LINES = 800
        END_OBJECT = IMAGE
        END
        """
    )

    assert required_string(label, "product_id") == "P1.IMG"
    assert optional_datetime(label, "IMAGE_TIME") == datetime(
        1980,
        11,
        12,
        12,
        34,
        56,
        tzinfo=UTC,
    )
    assert optional_float(label, "EXPOSURE_DURATION") == 1.5
    assert '"UNKNOWN_FIELD": "UNK"' in label.json()
    assert '"IMAGE": {"LINES": 800}' in label.json()


def test_required_missing_or_sentinel_fails() -> None:
    missing = parse_label("A = 1\nEND")
    sentinel = parse_label('PRODUCT_ID = "UNK"\nEND')

    with pytest.raises(PvlError, match="missing required"):
        required_string(missing, "PRODUCT_ID")
    with pytest.raises(PvlError, match="missing required"):
        required_string(sentinel, "PRODUCT_ID")


def test_malformed_label_fails() -> None:
    with pytest.raises(PvlError, match="unparseable"):
        parse_label("OBJECT = IMAGE\nLINES =")
