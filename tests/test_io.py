import numpy as np
import pytest

from tests.fixture_factory import label_text, vicar_bytes
from voyager_flyby.io import pvl, vicar


def test_pvl_parses_required_values():
    label = pvl.parse(label_text("TEST_GEOMED.IMG"))
    assert label["PRODUCT_ID"] == "TEST_GEOMED.IMG"
    assert pvl.quantity_seconds(label["EXPOSURE_DURATION"]) == pytest.approx(2.88)
    assert pvl.parse_utc(label["IMAGE_TIME"]).isoformat() == "1980-10-01T00:00:00+00:00"


def test_pvl_reports_malformed_and_missing_fields():
    with pytest.raises(pvl.PvlError, match="invalid PVL"):
        pvl.parse("OBJECT =")
    with pytest.raises(pvl.PvlError, match="missing required"):
        pvl.required({}, "PRODUCT_ID")


def test_vicar_decodes_little_endian_halfword_image():
    expected = (np.arange(1_000_000).reshape(1000, 1000) % 2048).astype(np.int16)
    actual = vicar.decode(vicar_bytes(expected))
    assert actual.dtype == np.float32
    np.testing.assert_array_equal(actual, expected.astype(np.float32))


def test_vicar_rejects_truncation_and_unsupported_format():
    data = vicar_bytes(np.zeros((1000, 1000), dtype=np.int16))
    with pytest.raises(vicar.VicarError, match="truncated"):
        vicar.decode(data[:-1])
    invalid = data.replace(b"FORMAT='HALF'", b"FORMAT='DOUB'")
    with pytest.raises(vicar.VicarError, match="unsupported"):
        vicar.decode(invalid)
