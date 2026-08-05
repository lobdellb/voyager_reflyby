from __future__ import annotations

from io import BytesIO, StringIO
from pathlib import Path

import numpy as np
import pytest

from voyager_flyby.io.vicar import (
    VicarError,
    decode_vicar,
    parse_vicar_header,
)

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "vicar"


def test_decodes_truthful_halfword_image_from_stream() -> None:
    expected = np.array([[-3, 0, 7], [100, 200, 300]], dtype=np.int16)
    encoded = build_vicar(expected, sample_format="HALF", byte_order=">")

    result = decode_vicar(BytesIO(encoded))

    np.testing.assert_array_equal(result, expected.astype(np.float32))
    assert result.shape == (2, 3)
    assert result.dtype == np.float32
    assert result.flags.c_contiguous


def test_decodes_local_path_and_low_endian_samples(tmp_path: Path) -> None:
    expected = np.array([[1, 256], [-2, 1024]], dtype=np.int16)
    path = tmp_path / "little-endian.img"
    path.write_bytes(build_vicar(expected, sample_format="HALF", byte_order="<"))

    result = decode_vicar(path)

    np.testing.assert_array_equal(result, expected.astype(np.float32))


def test_vicar_dimensions_win_over_companion_pds_label() -> None:
    pds_label = (FIXTURE_DIR / "dishonest_dimensions.lbl").read_text()
    expected = np.arange(6, dtype=np.uint8).reshape(2, 3)

    result = decode_vicar(BytesIO(build_vicar(expected, sample_format="BYTE")))

    assert "LINES = 1000" in pds_label
    assert "LINE_SAMPLES = 1000" in pds_label
    assert result.shape == (2, 3)


def test_header_drives_label_record_and_binary_offsets() -> None:
    expected = np.array([[10, 11, 12], [20, 21, 22]], dtype=np.int16)
    encoded = build_vicar(
        expected,
        sample_format="HALF",
        byte_order=">",
        binary_prefix_bytes=2,
        binary_header_records=2,
    )

    header = parse_vicar_header(BytesIO(encoded))
    result = decode_vicar(BytesIO(encoded))

    assert header.label_size % header.record_size == 0
    assert header.record_size == 8
    assert header.binary_prefix_bytes == 2
    assert header.binary_header_records == 2
    assert header.data_offset == header.label_size + 2 * header.record_size
    np.testing.assert_array_equal(result, expected.astype(np.float32))


@pytest.mark.parametrize(
    ("sample_format", "dtype", "byte_order"),
    [
        ("BYTE", np.uint8, ">"),
        ("HALF", np.int16, ">"),
        ("FULL", np.int32, "<"),
        ("REAL", np.float32, ">"),
        ("DOUB", np.float64, "<"),
    ],
)
def test_supported_sample_formats_return_contiguous_float32(
    sample_format: str,
    dtype: type[np.generic],
    byte_order: str,
) -> None:
    expected = np.array([[1, 2], [3, 4]], dtype=dtype)

    result = decode_vicar(
        BytesIO(
            build_vicar(
                expected,
                sample_format=sample_format,
                byte_order=byte_order,
            )
        )
    )

    np.testing.assert_array_equal(result, expected.astype(np.float32))
    assert result.dtype == np.float32
    assert result.flags.c_contiguous


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"not a vicar file", "begin with a valid LBLSIZE"),
        (b"LBLSIZE=100 ", "truncated VICAR label"),
        (b"LBLSIZE=32 RECSIZE=1 NL=1 NS=1 \xff", "not ASCII"),
    ],
)
def test_rejects_invalid_or_truncated_headers(data: bytes, message: str) -> None:
    with pytest.raises(VicarError, match=message):
        decode_vicar(BytesIO(data))


@pytest.mark.parametrize(
    ("header_updates", "message"),
    [
        ({"FORMAT": "COMP"}, "unsupported VICAR FORMAT"),
        ({"INTFMT": "MIDDLE"}, "unsupported VICAR INTFMT"),
        ({"FORMAT": "REAL", "REALFMT": "VAX"}, "unsupported VICAR REALFMT"),
        ({"ORG": "BIL"}, "unsupported VICAR organization"),
        ({"NB": "2"}, "only single-band"),
    ],
)
def test_rejects_unsupported_headers(
    header_updates: dict[str, str], message: str
) -> None:
    image = np.array([[1, 2]], dtype=np.int16)
    encoded = build_vicar(image, header_updates=header_updates)

    with pytest.raises(VicarError, match=message):
        decode_vicar(BytesIO(encoded))


@pytest.mark.parametrize(
    ("header_updates", "label_size", "message"),
    [
        ({"RECSIZE": "5"}, None, "RECSIZE=5, expected 6"),
        ({"N1": "4"}, None, "N1=4, expected 3"),
        ({"N2": "3"}, None, "N2=3, expected 2"),
        ({"NBB": "-1"}, None, "NBB must be non-negative"),
        ({}, 241, "LBLSIZE must be a multiple of RECSIZE"),
    ],
)
def test_rejects_invalid_record_geometry(
    header_updates: dict[str, str],
    label_size: int | None,
    message: str,
) -> None:
    image = np.arange(6, dtype=np.int16).reshape(2, 3)
    encoded = build_vicar(
        image,
        header_updates=header_updates,
        label_size=label_size,
    )

    with pytest.raises(VicarError, match=message):
        decode_vicar(BytesIO(encoded))


def test_rejects_payload_truncated_against_own_header() -> None:
    image = np.arange(12, dtype=np.int16).reshape(3, 4)
    encoded = build_vicar(image)

    with pytest.raises(VicarError, match="truncated VICAR payload"):
        decode_vicar(BytesIO(encoded[:-1]))


def test_stream_must_be_binary() -> None:
    with pytest.raises(TypeError, match="must return bytes"):
        decode_vicar(StringIO("LBLSIZE=1"))


def build_vicar(
    image: np.ndarray,
    *,
    sample_format: str = "HALF",
    byte_order: str = ">",
    binary_prefix_bytes: int = 0,
    binary_header_records: int = 0,
    header_updates: dict[str, str] | None = None,
    label_size: int | None = None,
) -> bytes:
    """Build a tiny VICAR byte stream with deterministic record contents."""
    if image.ndim != 2:
        raise ValueError("test images must be two-dimensional")
    lines, samples = image.shape
    dtype = sample_dtype(sample_format, byte_order)
    record_size = binary_prefix_bytes + samples * dtype.itemsize
    if label_size is None:
        label_size = record_size * ((240 + record_size - 1) // record_size)

    values = {
        "LBLSIZE": str(label_size),
        "FORMAT": f"'{sample_format}'",
        "TYPE": "'IMAGE'",
        "RECSIZE": str(record_size),
        "ORG": "'BSQ'",
        "NL": str(lines),
        "NS": str(samples),
        "NB": "1",
        "N1": str(samples),
        "N2": str(lines),
        "N3": "1",
        "NBB": str(binary_prefix_bytes),
        "NLB": str(binary_header_records),
        "INTFMT": "'HIGH'" if byte_order == ">" else "'LOW'",
        "REALFMT": "'IEEE'" if byte_order == ">" else "'RIEEE'",
    }
    values.update(header_updates or {})
    label = " ".join(f"{key}={value}" for key, value in values.items()).encode("ascii")
    if len(label) > label_size:
        raise ValueError("test VICAR label does not fit in LBLSIZE")
    label = label.ljust(label_size, b" ")

    declared_record_size = int(values["RECSIZE"])
    binary_header = b"H" * (binary_header_records * declared_record_size)
    records = []
    encoded_image = image.astype(dtype, copy=False)
    for line in encoded_image:
        records.append(b"P" * binary_prefix_bytes + line.tobytes())
    return label + binary_header + b"".join(records)


def sample_dtype(sample_format: str, byte_order: str) -> np.dtype:
    kind = {
        "BYTE": "u1",
        "HALF": "i2",
        "FULL": "i4",
        "REAL": "f4",
        "DOUB": "f8",
        "COMP": "i2",
    }[sample_format]
    return np.dtype(kind if kind == "u1" else f"{byte_order}{kind}")
