import numpy as np
import pytest
from conftest import fixture_bytes

from voyager_flyby.io import vicar


def _real_header() -> bytes:
    return fixture_bytes("real_vicar_header.bin")


def _pixels(fill: int = 7) -> bytes:
    return np.full((1000, 1000), fill, dtype="<i2").tobytes()


def test_decode_real_header_synthetic_pixels():
    arr = np.arange(1000 * 1000, dtype=np.int32).astype("<i2")
    image = vicar.decode_image(_real_header() + arr.tobytes())
    assert image.shape == (1000, 1000)
    assert image.dtype == np.float32
    assert image[0, 0] == 0.0
    assert image[0, 999] == 999.0
    assert image[1, 0] == 1000.0  # row-major layout


def test_decode_negative_values():
    image = vicar.decode_image(_real_header() + _pixels(-42))
    assert image[500, 500] == -42.0


def test_rejects_non_vicar():
    with pytest.raises(vicar.VicarError, match="LBLSIZE"):
        vicar.decode_image(b"PNG not a vicar file" * 100)


def test_rejects_unsupported_format():
    header = _real_header().replace(b"FORMAT='HALF'", b"FORMAT='REAL'")
    with pytest.raises(vicar.VicarError, match="FORMAT"):
        vicar.decode_image(header + _pixels())


def test_rejects_big_endian():
    header = _real_header().replace(b"INTFMT='LOW'", b"INTFMT='HIGH'")
    with pytest.raises(vicar.VicarError, match="INTFMT"):
        vicar.decode_image(header + _pixels())


def test_rejects_binary_prefixes():
    header = _real_header().replace(b"NBB=0", b"NBB=4")
    with pytest.raises(vicar.VicarError, match="NBB"):
        vicar.decode_image(header + _pixels())


def test_rejects_truncated_pixels():
    with pytest.raises(vicar.VicarError, match="truncated"):
        vicar.decode_image(_real_header() + _pixels()[:-2])
