"""Decode two-dimensional images from an embedded VICAR label.

VICAR image files describe their own byte layout.  In particular, the label
size and record size in this module are deliberately not supplied by a PDS
label sitting next to the image file.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

import numpy as np
from numpy.typing import NDArray


class VicarError(ValueError):
    """Raised when a VICAR image cannot be decoded from its own declarations."""


@dataclass(frozen=True)
class VicarHeader:
    """The VICAR fields needed to locate and decode a single-band image."""

    label_size: int
    record_size: int
    lines: int
    line_samples: int
    sample_format: str
    integer_format: str | None
    real_format: str | None
    binary_prefix_bytes: int
    binary_header_records: int


_LABEL_SIZE_RE = re.compile(rb"(?:^|\s)LBLSIZE\s*=\s*([0-9]+)(?=\s|$)", re.ASCII)
_ITEM_RE = re.compile(
    r"(?P<key>[A-Za-z][A-Za-z0-9_]*)\s*=\s*"
    r"(?P<value>'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"|[^\s\x00]+)"
)
_LAYOUT_FIELDS = frozenset(
    {
        "LBLSIZE",
        "RECSIZE",
        "NL",
        "NS",
        "FORMAT",
        "INTFMT",
        "REALFMT",
        "NB",
        "NBB",
        "NLB",
    }
)


def _as_bytes(
    source: bytes | bytearray | memoryview | BinaryIO | os.PathLike[str],
) -> bytes:
    if isinstance(source, bytes):
        return source
    if isinstance(source, (bytearray, memoryview)):
        return bytes(source)
    if isinstance(source, os.PathLike):
        return Path(source).read_bytes()
    read = getattr(source, "read", None)
    if read is None:
        raise TypeError("VICAR source must be bytes, a binary file, or a path")
    data = read()
    if not isinstance(data, bytes):
        raise TypeError("VICAR binary file returned non-bytes data")
    return data


def _label_size(data: bytes) -> int:
    # LBLSIZE is the first VICAR system-label item.  A small allowance for
    # leading whitespace makes errors from hand-built fixtures less surprising
    # without searching arbitrary binary data for a false label.
    match = _LABEL_SIZE_RE.search(data[:256])
    if match is None or data[: match.start()].strip():
        raise VicarError("unreadable VICAR header: LBLSIZE must be first")
    value = int(match.group(1))
    if value <= 0:
        raise VicarError("invalid VICAR LBLSIZE: expected a positive integer")
    if value > len(data):
        raise VicarError(
            f"truncated VICAR label: LBLSIZE={value}, file has {len(data)} bytes"
        )
    return value


def _parse_items(label: bytes) -> dict[str, str]:
    try:
        text = label.decode("ascii")
    except UnicodeDecodeError as exc:
        raise VicarError("unreadable VICAR header: label is not ASCII") from exc

    items: dict[str, str] = {}
    for match in _ITEM_RE.finditer(text):
        key = match.group("key").upper()
        raw_value = match.group("value")
        if raw_value[:1] in {"'", '"'}:
            quote = raw_value[0]
            value = raw_value[1:-1].replace(quote * 2, quote)
        else:
            value = raw_value
        if key in items and key in _LAYOUT_FIELDS:
            raise VicarError(f"duplicate VICAR header field: {key}")
        items[key] = value
    return items


def _positive_int(items: dict[str, str], key: str) -> int:
    try:
        value = int(items[key])
    except KeyError as exc:
        raise VicarError(f"missing VICAR header field: {key}") from exc
    except ValueError as exc:
        raise VicarError(f"invalid VICAR {key}: {items[key]!r}") from exc
    if value <= 0:
        raise VicarError(f"invalid VICAR {key}: expected a positive integer")
    return value


def _nonnegative_int(items: dict[str, str], key: str) -> int:
    if key not in items:
        return 0
    try:
        value = int(items[key])
    except ValueError as exc:
        raise VicarError(f"invalid VICAR {key}: {items[key]!r}") from exc
    if value < 0:
        raise VicarError(f"invalid VICAR {key}: expected a non-negative integer")
    return value


def parse_header(
    source: bytes | bytearray | memoryview | BinaryIO | os.PathLike[str],
) -> VicarHeader:
    """Parse the embedded VICAR system label from *source*.

    Only layout information from this label is returned.  A neighboring PDS
    label is intentionally neither accepted nor consulted.
    """

    data = _as_bytes(source)
    label_size = _label_size(data)
    items = _parse_items(data[:label_size])

    parsed_label_size = _positive_int(items, "LBLSIZE")
    if parsed_label_size != label_size:
        raise VicarError("inconsistent VICAR LBLSIZE declaration")

    record_size = _positive_int(items, "RECSIZE")
    lines = _positive_int(items, "NL")
    line_samples = _positive_int(items, "NS")

    try:
        sample_format = items["FORMAT"].upper()
    except KeyError as exc:
        raise VicarError("missing VICAR header field: FORMAT") from exc

    if label_size % record_size:
        raise VicarError("invalid VICAR layout: LBLSIZE must be a multiple of RECSIZE")

    bands = _positive_int(items, "NB") if "NB" in items else 1
    if bands != 1:
        raise VicarError(f"unsupported VICAR band count: NB={bands}; expected 1")

    return VicarHeader(
        label_size=label_size,
        record_size=record_size,
        lines=lines,
        line_samples=line_samples,
        sample_format=sample_format,
        integer_format=items.get("INTFMT", None),
        real_format=items.get("REALFMT", None),
        binary_prefix_bytes=_nonnegative_int(items, "NBB"),
        binary_header_records=_nonnegative_int(items, "NLB"),
    )


def _sample_dtype(header: VicarHeader) -> np.dtype:
    sample_format = header.sample_format
    if sample_format == "BYTE":
        return np.dtype("u1")

    integer_codes = {"HALF": "i2", "FULL": "i4"}
    if sample_format in integer_codes:
        integer_format = (header.integer_format or "").upper()
        byte_order = {"HIGH": ">", "LOW": "<"}.get(integer_format)
        if byte_order is None:
            raise VicarError(
                f"unsupported VICAR INTFMT for {sample_format}: "
                f"{header.integer_format!r}"
            )
        return np.dtype(byte_order + integer_codes[sample_format])

    real_codes = {"REAL": "f4", "DOUB": "f8"}
    if sample_format in real_codes:
        real_format = (header.real_format or "").upper()
        byte_order = {"IEEE": ">", "RIEEE": "<"}.get(real_format)
        if byte_order is None:
            raise VicarError(
                f"unsupported VICAR REALFMT for {sample_format}: {header.real_format!r}"
            )
        return np.dtype(byte_order + real_codes[sample_format])

    raise VicarError(f"unsupported VICAR FORMAT: {sample_format!r}")


def read_image(
    source: bytes | bytearray | memoryview | BinaryIO | os.PathLike[str],
) -> NDArray[np.float32]:
    """Decode a single-band VICAR image as a two-dimensional ``float32`` array."""

    data = _as_bytes(source)
    header = parse_header(data)
    dtype = _sample_dtype(header)

    sample_bytes = header.line_samples * dtype.itemsize
    occupied_record_bytes = header.binary_prefix_bytes + sample_bytes
    if occupied_record_bytes > header.record_size:
        raise VicarError(
            "invalid VICAR layout: NBB plus sample bytes exceeds RECSIZE "
            f"({occupied_record_bytes} > {header.record_size})"
        )

    data_offset = header.label_size + header.binary_header_records * header.record_size
    required_size = data_offset + header.lines * header.record_size
    if len(data) < required_size:
        raise VicarError(
            "truncated VICAR image: header declares "
            f"{required_size} bytes, file has {len(data)}"
        )

    image = np.empty((header.lines, header.line_samples), dtype=np.float32)
    for line_number in range(header.lines):
        record_offset = data_offset + line_number * header.record_size
        samples_offset = record_offset + header.binary_prefix_bytes
        samples_end = samples_offset + sample_bytes
        samples = np.frombuffer(
            data, dtype=dtype, count=header.line_samples, offset=samples_offset
        )
        if samples.nbytes != sample_bytes or samples_end > len(data):
            # The total-size check above should make this unreachable, but keep
            # the error local if the record math changes later.
            raise VicarError(f"truncated VICAR image record at line {line_number}")
        image[line_number] = samples

    return image


def decode_image(data: bytes | bytearray | memoryview) -> NDArray[np.float32]:
    """Decode VICAR bytes; an explicit bytes-oriented alias for ``read_image``."""

    return read_image(data)


__all__ = [
    "VicarError",
    "VicarHeader",
    "decode_image",
    "parse_header",
    "read_image",
]
