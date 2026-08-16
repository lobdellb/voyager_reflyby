import io

import numpy as np
import pytest

from tests.helpers import make_vicar
from voyager_flyby.io.vicar import VicarError, decode_vicar


def test_vicar_dimensions_come_from_embedded_header() -> None:
    source = np.arange(12, dtype=np.int16).reshape(3, 4)

    decoded, header = decode_vicar(make_vicar(source))

    assert decoded.dtype == np.float32
    assert decoded.shape == (3, 4)
    np.testing.assert_array_equal(decoded, source.astype(np.float32))
    assert (header["NL"], header["NS"]) == (3, 4)


def test_vicar_honors_prefix_padding_and_big_endian() -> None:
    source = np.array([[-2, 257], [3, 1024]], dtype=np.int16)

    decoded, _ = decode_vicar(
        make_vicar(
            source,
            nbb=3,
            record_padding=5,
            intfmt="HIGH",
        )
    )

    np.testing.assert_array_equal(decoded, source.astype(np.float32))


def test_vicar_decodes_byte_images() -> None:
    source = np.array([[0, 1, 255]], dtype=np.uint8)

    decoded, _ = decode_vicar(make_vicar(source))

    np.testing.assert_array_equal(decoded, source.astype(np.float32))


def test_truncated_vicar_fails() -> None:
    encoded = make_vicar(np.ones((3, 4), dtype=np.int16))

    with pytest.raises(VicarError, match="truncated"):
        decode_vicar(encoded[:-1])


def test_non_seekable_small_header_decodes() -> None:
    class NonSeekable(io.BytesIO):
        def seek(self, *args, **kwargs):
            raise OSError

    source = np.array([[42]], dtype=np.int16)
    encoded = make_vicar(source, label_size=128)

    decoded, _header = decode_vicar(NonSeekable(encoded))

    np.testing.assert_array_equal(decoded, source.astype(np.float32))
