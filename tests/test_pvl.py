"""Tests for preserved and normalized PVL label parsing."""

from __future__ import annotations

import io
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from voyager_flyby import config
from voyager_flyby.io.pvl import (
    MissingRequiredFieldError,
    PvlLabel,
    PvlParseError,
    PvlValueError,
    parse_label,
)

FIXTURES = Path(__file__).parent / "fixtures" / "pvl"


def test_parse_binary_stream_preserves_full_json_mapping() -> None:
    with (FIXTURES / "representative.lbl").open("rb") as stream:
        label = parse_label(stream)

    assert label.raw["PRODUCT_ID"] == "C1636936_GEOMED"
    assert label.raw["TARGET_NAME"] == "UNKNOWN_MOON"
    assert label.raw["UNKNOWN_TIME"] == "UNK"
    assert label.raw["FILTER_NAME"] == ["CLEAR", "VIOLET"]
    assert label.raw["TELEMETRY"] == {"SCAN_MODE_ID": "3:1"}
    assert json.loads(label.to_json(sort_keys=True)) == label.raw


@pytest.mark.parametrize("sentinel", config.PVL_UNKNOWN_SENTINELS)
@pytest.mark.parametrize("form", ["bare", "quoted", "mixed_case"])
def test_every_unknown_sentinel_normalizes_only_on_access(
    sentinel: str, form: str
) -> None:
    if form == "bare":
        raw_value = sentinel
    elif form == "quoted":
        raw_value = f'"  {sentinel}  "'
    else:
        raw_value = f'"{sentinel.swapcase()}"'

    label = parse_label(f"OPTIONAL = {raw_value}\nEND\n")

    assert label.get("OPTIONAL") is None
    expected_raw = sentinel.swapcase() if form == "mixed_case" else sentinel
    assert label.raw["OPTIONAL"].strip() == expected_raw


def test_absent_value_is_none_and_substring_is_not_unknown() -> None:
    label = parse_label('TARGET_NAME = "UNKNOWN_MOON"\nEND\n')

    assert label.get("IMAGE_TIME") is None
    assert label.get("TARGET_NAME") == "UNKNOWN_MOON"


def test_typed_values_are_utc_and_numeric() -> None:
    label = parse_label(
        "IMAGE_TIME = 1980-10-26T12:34:56.125-05:00\n"
        "ORDINAL_TIME = 1980-300T12:34:56.125Z\n"
        "EXPOSURE_DURATION = 3.2E-1 <SECONDS>\n"
        "END\n"
    )

    assert label.get_datetime("IMAGE_TIME") == datetime(
        1980, 10, 26, 17, 34, 56, 125000, tzinfo=UTC
    )
    assert label.get_datetime("ORDINAL_TIME") == datetime(
        1980, 10, 26, 12, 34, 56, 125000, tzinfo=UTC
    )
    assert label.get_float("EXPOSURE_DURATION") == pytest.approx(0.32)


def test_typed_sentinels_remain_none() -> None:
    label = parse_label('IMAGE_TIME = "UNK"\nEXPOSURE_DURATION = null\nEND\n')

    assert label.get_datetime("IMAGE_TIME") is None
    assert label.get_float("EXPOSURE_DURATION") is None
    assert label.raw == {"IMAGE_TIME": "UNK", "EXPOSURE_DURATION": "null"}


@pytest.mark.parametrize(
    ("text", "method", "field"),
    [
        ("IMAGE_TIME = yesterday\nEND\n", "get_datetime", "IMAGE_TIME"),
        ("EXPOSURE_DURATION = fast\nEND\n", "get_float", "EXPOSURE_DURATION"),
    ],
)
def test_malformed_non_sentinel_typed_values_raise(
    text: str, method: str, field: str
) -> None:
    label = parse_label(text)

    with pytest.raises(PvlValueError, match=field):
        getattr(label, method)(field)


@pytest.mark.parametrize(
    "text",
    [
        'INSTRUMENT_NAME = "CAMERA"\nEND\n',
        'PRODUCT_ID = "unk"\nINSTRUMENT_NAME = "CAMERA"\nEND\n',
    ],
)
def test_required_fields_reject_missing_or_sentinel(text: str) -> None:
    label = parse_label(text)

    with pytest.raises(MissingRequiredFieldError, match="PRODUCT_ID"):
        label.require_fields()


def test_required_fields_can_be_selected_by_caller() -> None:
    label = parse_label("FIELD = value\nEND\n")

    assert label.require_fields(["FIELD"]) is label
    assert label.require("field") == "value"


def test_text_and_byte_sources_are_supported() -> None:
    text = "A = 1\nB = 2.5\nEND\n"

    assert parse_label(text).raw == {"A": 1, "B": 2.5}
    assert parse_label(text.encode("ascii")).raw == {"A": 1, "B": 2.5}
    assert parse_label(io.StringIO(text)).raw == {"A": 1, "B": 2.5}
    assert parse_label(io.BytesIO(text.encode("ascii"))).raw == {"A": 1, "B": 2.5}


@pytest.mark.parametrize(
    "text",
    [
        "NOT_AN_ASSIGNMENT\nEND\n",
        'VALUE = "unterminated\nEND\n',
        "VALUES = (1, 2\nEND\n",
        "END_GROUP = ORPHAN\nEND\n",
        "GROUP = A\nEND_GROUP = B\nEND\n",
    ],
)
def test_structurally_malformed_labels_raise(text: str) -> None:
    with pytest.raises(PvlParseError):
        parse_label(text)


def test_raw_mapping_is_json_serializable() -> None:
    label = PvlLabel({"TEXT": "UNK", "INTEGER": 1, "FLOAT": 2.5, "VALUES": ["A", "B"]})

    assert json.loads(json.dumps(label.raw)) == label.raw
