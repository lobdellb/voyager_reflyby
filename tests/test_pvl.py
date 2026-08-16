from __future__ import annotations

from datetime import UTC, datetime

import pytest

from voyager_flyby import config
from voyager_flyby.io import pvl


@pytest.mark.parametrize("sentinel", config.PVL_UNKNOWN_SENTINELS)
@pytest.mark.parametrize(
    "template",
    ["{}", '"{}"', "'{}'", '"  {}  "'],
)
def test_unknown_sentinels_are_none(sentinel: str, template: str) -> None:
    value = template.format(sentinel.swapcase())
    assert pvl.nullable_value(value) is None


def test_absent_and_substring_values() -> None:
    label = pvl.parse('PDS_VERSION_ID = PDS3\nTARGET_NAME = "UNKNOWN_MOON"\nEND\n')
    assert label.get("MISSING") is None
    assert label.get("TARGET_NAME") == "UNKNOWN_MOON"


def test_typed_values_and_json_preservation() -> None:
    label = pvl.parse(
        """
        PDS_VERSION_ID = PDS3
        IMAGE_TIME = 1980-11-01T01:02:03
        EXPOSURE_DURATION = 1.5 <SECOND>
        OPTIONAL = "UNK"
        END
        """
    )
    assert pvl.optional_datetime(label, "IMAGE_TIME") == datetime(
        1980,
        11,
        1,
        1,
        2,
        3,
        tzinfo=UTC,
    )
    assert pvl.optional_float(label, "EXPOSURE_DURATION") == 1.5
    assert '"OPTIONAL": "UNK"' in label.json_text


def test_malformed_label_raises() -> None:
    with pytest.raises(pvl.PvlError):
        pvl.parse("OBJECT = IMAGE\n")


def test_required_unknown_raises() -> None:
    label = pvl.parse('PRODUCT_ID = "UNK"\nEND\n')
    with pytest.raises(pvl.PvlError, match="missing required"):
        pvl.require_text(label, "PRODUCT_ID")
