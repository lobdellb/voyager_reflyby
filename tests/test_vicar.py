from __future__ import annotations

import numpy as np
import pytest

from tests.conftest import vicar_bytes
from voyager_flyby.io import vicar


def test_dimensions_and_values_come_from_vicar_header() -> None:
    values = np.arange(12, dtype=np.int16).reshape(3, 4)
    image = vicar.decode(vicar_bytes((3, 4), values=values))
    assert image.shape == (3, 4)
    assert image.dtype == np.float32
    np.testing.assert_array_equal(image, values)


def test_pds_shape_is_irrelevant_to_decoder() -> None:
    assert vicar.decode(vicar_bytes((800, 800))).shape == (800, 800)


def test_truncated_payload_raises() -> None:
    content = vicar_bytes((4, 4))
    with pytest.raises(vicar.VicarError, match="truncated"):
        vicar.decode(content[:-1])


def test_unsupported_format_raises() -> None:
    content = vicar_bytes((2, 2)).replace(b"FORMAT='HALF'", b"FORMAT='BYTE'")
    with pytest.raises(vicar.VicarError, match="FORMAT"):
        vicar.decode(content)
