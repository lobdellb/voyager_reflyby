"""Unit tests for io/vicar.py."""

import numpy as np
import pytest

from voyager_flyby.io.vicar import build_vicar_bytes, decode_vicar


def test_roundtrip_half():
    arr = np.arange(100, dtype=np.float32).reshape(10, 10)
    blob = build_vicar_bytes(arr, format="HALF")
    out = decode_vicar(blob)
    assert out.shape == (10, 10)
    assert out.dtype == np.float32
    np.testing.assert_allclose(out, arr, atol=0)


def test_vicar_shape_not_from_label_claim():
    """Decoder uses NL/NS from VICAR header (800), independent of any PDS claim."""
    arr = np.full((800, 800), 7.0, dtype=np.float32)
    blob = build_vicar_bytes(arr, format="HALF")
    out = decode_vicar(blob)
    assert out.shape == (800, 800)


def test_truncated_raises():
    arr = np.ones((20, 20), dtype=np.float32)
    blob = build_vicar_bytes(arr, format="HALF")
    # chop image data
    with pytest.raises(ValueError, match="truncated|invalid LBLSIZE|LBLSIZE"):
        decode_vicar(blob[:200])


def test_missing_lblsize_raises():
    with pytest.raises(ValueError):
        decode_vicar(b"NOT A VICAR FILE" + b"\0" * 100)
