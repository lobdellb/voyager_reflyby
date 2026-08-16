from __future__ import annotations

import numpy as np
import pytest

from tests.helpers import make_vicar
from voyager_flyby.io.vicar import VICARError, decode_image, parse_header


def test_vicar_decodes_header_dimensions_and_float32():
    source = np.arange(12, dtype=np.int16).reshape(3, 4)
    content = make_vicar(source, prefix_bytes=2, extra_record_bytes=4)
    header = parse_header(content)
    assert (header.lines, header.samples) == (3, 4)
    actual = decode_image(content)
    assert actual.dtype == np.float32
    np.testing.assert_array_equal(actual, source)


def test_vicar_shape_is_independent_of_pds_label():
    pds_claimed_shape = (1000, 1000)
    content = make_vicar(np.zeros((8, 8), dtype=np.int16))
    actual = decode_image(content)
    assert actual.shape == (8, 8)
    assert actual.shape != pds_claimed_shape


def test_vicar_rejects_truncation_relative_to_own_header():
    content = make_vicar(np.zeros((8, 8), dtype=np.int16))
    with pytest.raises(VICARError, match="payload is truncated"):
        decode_image(content[:-1])


def test_vicar_rejects_missing_header():
    with pytest.raises(VICARError, match="missing LBLSIZE"):
        decode_image(b"not a VICAR file")
