from __future__ import annotations

import io
from pathlib import Path

import numpy as np
import pytest

from voyager_flyby.io.vicar import VicarError, parse_header, read_image

FIXTURES = Path(__file__).parent / "fixtures" / "vicar"


def _vicar_bytes(
    values: np.ndarray,
    *,
    sample_format: str,
    integer_format: str | None = None,
    real_format: str | None = None,
    label_size: int = 240,
    record_size: int | None = None,
    binary_prefix_bytes: int = 0,
    binary_header_records: int = 0,
    bands: int = 1,
    extra_fields: tuple[str, ...] = (),
) -> bytes:
    lines, line_samples = values.shape
    sample_bytes = values.dtype.itemsize * line_samples
    if record_size is None:
        record_size = binary_prefix_bytes + sample_bytes
    if label_size % record_size:
        label_size += record_size - label_size % record_size

    fields = [
        f"LBLSIZE={label_size}",
        f"FORMAT='{sample_format}'",
        f"RECSIZE={record_size}",
        f"NL={lines}",
        f"NS={line_samples}",
        f"NB={bands}",
        f"NBB={binary_prefix_bytes}",
        f"NLB={binary_header_records}",
    ]
    if integer_format is not None:
        fields.append(f"INTFMT='{integer_format}'")
    if real_format is not None:
        fields.append(f"REALFMT='{real_format}'")
    fields.extend(extra_fields)
    encoded_label = (" ".join(fields) + " ").encode("ascii")
    assert len(encoded_label) <= label_size

    contents = bytearray(encoded_label.ljust(label_size, b" "))
    contents.extend(b"H" * (binary_header_records * record_size))
    for line_number, row in enumerate(values):
        contents.extend(bytes([line_number % 256]) * binary_prefix_bytes)
        contents.extend(row.tobytes())
        padding = record_size - binary_prefix_bytes - sample_bytes
        contents.extend(b"P" * padding)
    return bytes(contents)


@pytest.mark.parametrize(
    ("sample_format", "declaration", "dtype"),
    [
        ("BYTE", {}, "u1"),
        ("HALF", {"integer_format": "LOW"}, "<i2"),
        ("HALF", {"integer_format": "HIGH"}, ">i2"),
        ("FULL", {"integer_format": "LOW"}, "<i4"),
        ("REAL", {"real_format": "IEEE"}, ">f4"),
        ("REAL", {"real_format": "RIEEE"}, "<f4"),
        ("DOUB", {"real_format": "IEEE"}, ">f8"),
    ],
)
def test_decodes_supported_sample_formats_and_byte_orders(
    sample_format: str, declaration: dict[str, str], dtype: str
) -> None:
    source_values = np.array([[-2, 0, 3], [7, 11, 19]], dtype=np.float32)
    encoded = source_values.astype(dtype)
    expected = encoded.astype(np.float32)

    actual = read_image(
        _vicar_bytes(encoded, sample_format=sample_format, **declaration)
    )

    assert actual.dtype == np.float32
    assert actual.shape == (2, 3)
    np.testing.assert_array_equal(actual, expected)


def test_uses_label_binary_header_record_prefix_and_record_padding() -> None:
    encoded = np.array([[1, 2, 3], [100, 200, 300]], dtype=">i2")
    contents = _vicar_bytes(
        encoded,
        sample_format="HALF",
        integer_format="HIGH",
        label_size=260,
        record_size=10,
        binary_prefix_bytes=2,
        binary_header_records=1,
    )

    header = parse_header(io.BytesIO(contents))
    actual = read_image(contents)

    assert header.label_size == 260
    assert header.record_size == 10
    assert header.binary_prefix_bytes == 2
    assert header.binary_header_records == 1
    np.testing.assert_array_equal(actual, encoded.astype(np.float32))


def test_accepts_repeated_non_layout_history_fields() -> None:
    encoded = np.array([[1, 2], [3, 4]], dtype="<i2")
    contents = _vicar_bytes(
        encoded,
        sample_format="HALF",
        integer_format="LOW",
        extra_fields=("TASK='COPY'", "TASK='GEOMA'"),
    )

    actual = read_image(contents)

    np.testing.assert_array_equal(actual, encoded.astype(np.float32))


def test_rejects_repeated_layout_fields_as_ambiguous() -> None:
    contents = _vicar_bytes(
        np.array([[1, 2]], dtype="u1"),
        sample_format="BYTE",
        extra_fields=("NS=99",),
    )

    with pytest.raises(VicarError, match="duplicate VICAR header field: NS"):
        read_image(contents)


def test_vicar_dimensions_win_over_misleading_pds_dimensions() -> None:
    pds_label = (FIXTURES / "misleading_pds.lbl").read_text()
    assert "LINES = 1000" in pds_label
    assert "LINE_SAMPLES = 1000" in pds_label
    encoded = np.arange(800 * 800, dtype="<i2").reshape(800, 800)
    contents = _vicar_bytes(
        encoded,
        sample_format="HALF",
        integer_format="LOW",
        label_size=3200,
        record_size=1600,
    )

    actual = read_image(contents)

    assert actual.shape == (800, 800)
    assert actual.dtype == np.float32
    np.testing.assert_array_equal(actual, encoded.astype(np.float32))


@pytest.mark.parametrize(
    "contents, message",
    [
        (b"not a VICAR image", "LBLSIZE"),
        (
            b"LBLSIZE=80 FORMAT='HALF' RECSIZE=4 NS=2 INTFMT='LOW' ".ljust(80, b" "),
            "NL",
        ),
        (
            b"LBLSIZE=81 FORMAT='BYTE' RECSIZE=2 NL=1 NS=2 ".ljust(81, b" "),
            "multiple of RECSIZE",
        ),
    ],
)
def test_rejects_malformed_headers(contents: bytes, message: str) -> None:
    with pytest.raises(VicarError, match=message):
        read_image(contents)


@pytest.mark.parametrize(
    ("sample_format", "declaration", "message"),
    [
        ("COMP", {}, "FORMAT"),
        ("HALF", {"integer_format": "MIDDLE"}, "INTFMT"),
        ("REAL", {"real_format": "VAX"}, "REALFMT"),
    ],
)
def test_rejects_unsupported_format_or_byte_order(
    sample_format: str, declaration: dict[str, str], message: str
) -> None:
    contents = _vicar_bytes(
        np.zeros((1, 2), dtype="u1"),
        sample_format=sample_format,
        **declaration,
    )

    with pytest.raises(VicarError, match=message):
        read_image(contents)


def test_rejects_record_too_small_for_declared_samples() -> None:
    contents = _vicar_bytes(
        np.array([[1, 2]], dtype="<i2"),
        sample_format="HALF",
        integer_format="LOW",
        record_size=4,
        binary_prefix_bytes=1,
    )

    with pytest.raises(VicarError, match="exceeds RECSIZE"):
        read_image(contents)


def test_rejects_multiple_bands_instead_of_flattening_them() -> None:
    contents = _vicar_bytes(
        np.array([[1, 2]], dtype="u1"), sample_format="BYTE", bands=2
    )

    with pytest.raises(VicarError, match="band count"):
        read_image(contents)


def test_rejects_truncation_relative_to_vicar_header() -> None:
    contents = _vicar_bytes(
        np.array([[1, 2], [3, 4]], dtype="<i2"),
        sample_format="HALF",
        integer_format="LOW",
        record_size=6,
    )

    with pytest.raises(VicarError, match="truncated VICAR image"):
        read_image(contents[:-1])


def test_reads_path(tmp_path: Path) -> None:
    path = tmp_path / "tiny.img"
    path.write_bytes(_vicar_bytes(np.array([[42]], dtype="u1"), sample_format="BYTE"))

    np.testing.assert_array_equal(read_image(path), np.array([[42]], np.float32))
