"""Decode single-band VICAR images from local files or binary streams."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import BinaryIO

import numpy as np
from numpy.typing import NDArray

type VicarSource = str | os.PathLike[str] | BinaryIO


class VicarError(ValueError):
    """Raised when a VICAR image is malformed or uses an unsupported layout."""


@dataclass(frozen=True)
class VicarHeader:
    """Structural fields from a VICAR system label."""

    label_size: int
    record_size: int
    lines: int
    line_samples: int
    sample_format: str
    organization: str
    bands: int
    binary_prefix_bytes: int
    binary_header_records: int
    int_format: str | None
    real_format: str | None
    values: Mapping[str, str]

    @property
    def data_offset(self) -> int:
        """Byte offset of the first image record."""
        return self.label_size + self.binary_header_records * self.record_size


_LABEL_SIZE_PATTERN = re.compile(rb"^\s*LBLSIZE\s*=\s*(\d+)", re.IGNORECASE)
_FIELD_PATTERN = re.compile(
    r"(?P<key>[A-Z][A-Z0-9_]*)\s*=\s*"
    r"(?P<value>'[^']*'|\"[^\"]*\"|\([^)]*\)|[^\s]+)",
    re.IGNORECASE,
)


def parse_vicar_header(source: VicarSource) -> VicarHeader:
    """Read and parse the VICAR system label at the start of ``source``.

    Binary streams are consumed from their current position.  The declared
    label must be completely present, ASCII, and internally consistent.
    """
    return _parse_header(_read_source(source))


def decode_vicar(source: VicarSource) -> NDArray[np.float32]:
    """Decode a supported, single-band VICAR image as contiguous ``float32``.

    Dimensions, the data offset, and record sizes come exclusively from the
    embedded VICAR label.  Companion PDS-label geometry is neither accepted nor
    consulted by this API.
    """
    data = _read_source(source)
    header = _parse_header(data)
    dtype = _sample_dtype(header)
    sample_bytes = dtype.itemsize
    expected_record_size = (
        header.binary_prefix_bytes + header.line_samples * sample_bytes
    )
    if header.record_size != expected_record_size:
        raise VicarError(
            "invalid VICAR record geometry: "
            f"RECSIZE={header.record_size}, expected {expected_record_size} "
            f"from NBB={header.binary_prefix_bytes}, "
            f"NS={header.line_samples}, and FORMAT={header.sample_format}"
        )

    payload_end = header.data_offset + header.lines * header.record_size
    if len(data) < payload_end:
        raise VicarError(
            "truncated VICAR payload: "
            f"need {payload_end} bytes from header geometry, got {len(data)}"
        )

    image_view = np.ndarray(
        shape=(header.lines, header.line_samples),
        dtype=dtype,
        buffer=data,
        offset=header.data_offset + header.binary_prefix_bytes,
        strides=(header.record_size, sample_bytes),
    )
    return np.ascontiguousarray(image_view, dtype=np.float32)


def _read_source(source: VicarSource) -> bytes:
    if isinstance(source, (str, os.PathLike)):
        with open(source, "rb") as stream:
            return stream.read()

    read = getattr(source, "read", None)
    if not callable(read):
        raise TypeError("VICAR source must be a path or binary stream")
    data = read()
    if not isinstance(data, bytes):
        raise TypeError("VICAR stream must return bytes")
    return data


def _parse_header(data: bytes) -> VicarHeader:
    label_match = _LABEL_SIZE_PATTERN.match(data)
    if label_match is None:
        raise VicarError("VICAR image must begin with a valid LBLSIZE field")
    label_size = _positive_int(label_match.group(1).decode("ascii"), "LBLSIZE")
    if label_size > len(data):
        raise VicarError(
            f"truncated VICAR label: LBLSIZE={label_size}, file has {len(data)} bytes"
        )

    label_bytes = data[:label_size]
    try:
        label_text = label_bytes.decode("ascii")
    except UnicodeDecodeError as error:
        raise VicarError("VICAR system label is not ASCII") from error

    values: dict[str, str] = {}
    for match in _FIELD_PATTERN.finditer(label_text):
        key = match.group("key").upper()
        value = _unquote(match.group("value"))
        values.setdefault(key, value)

    parsed_label_size = _required_positive_int(values, "LBLSIZE")
    if parsed_label_size != label_size:
        raise VicarError("VICAR LBLSIZE fields disagree")
    record_size = _required_positive_int(values, "RECSIZE")
    lines = _required_positive_int(values, "NL")
    line_samples = _required_positive_int(values, "NS")
    binary_prefix_bytes = _optional_nonnegative_int(values, "NBB", default=0)
    binary_header_records = _optional_nonnegative_int(values, "NLB", default=0)
    bands = _optional_positive_int(values, "NB", default=1)
    organization = values.get("ORG", "BSQ").upper()
    sample_format = _required_text(values, "FORMAT").upper()

    if label_size % record_size != 0:
        raise VicarError(
            "invalid VICAR record geometry: LBLSIZE must be a multiple of RECSIZE"
        )
    if organization != "BSQ":
        raise VicarError(f"unsupported VICAR organization: {organization!r}")
    if bands != 1:
        raise VicarError(f"only single-band VICAR images are supported, got NB={bands}")
    _validate_optional_dimension(values, "N1", line_samples)
    _validate_optional_dimension(values, "N2", lines)
    _validate_optional_dimension(values, "N3", bands)

    return VicarHeader(
        label_size=label_size,
        record_size=record_size,
        lines=lines,
        line_samples=line_samples,
        sample_format=sample_format,
        organization=organization,
        bands=bands,
        binary_prefix_bytes=binary_prefix_bytes,
        binary_header_records=binary_header_records,
        int_format=_optional_text(values, "INTFMT"),
        real_format=_optional_text(values, "REALFMT"),
        values=MappingProxyType(values),
    )


def _sample_dtype(header: VicarHeader) -> np.dtype:
    sample_format = header.sample_format
    if sample_format == "BYTE":
        return np.dtype("u1")

    if sample_format in {"HALF", "FULL"}:
        int_format = (header.int_format or "HIGH").upper()
        byte_order = {"HIGH": ">", "LOW": "<"}.get(int_format)
        if byte_order is None:
            raise VicarError(f"unsupported VICAR INTFMT: {int_format!r}")
        kind = "i2" if sample_format == "HALF" else "i4"
        return np.dtype(f"{byte_order}{kind}")

    if sample_format in {"REAL", "DOUB"}:
        real_format = (header.real_format or "IEEE").upper()
        byte_order = {"IEEE": ">", "RIEEE": "<"}.get(real_format)
        if byte_order is None:
            raise VicarError(f"unsupported VICAR REALFMT: {real_format!r}")
        kind = "f4" if sample_format == "REAL" else "f8"
        return np.dtype(f"{byte_order}{kind}")

    raise VicarError(f"unsupported VICAR FORMAT: {sample_format!r}")


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
        return value[1:-1]
    return value


def _required_text(values: Mapping[str, str], key: str) -> str:
    value = values.get(key)
    if value is None or not value.strip():
        raise VicarError(f"VICAR header is missing {key}")
    return value.strip()


def _required_positive_int(values: Mapping[str, str], key: str) -> int:
    return _positive_int(_required_text(values, key), key)


def _positive_int(value: str, key: str) -> int:
    parsed = _parse_int(value, key)
    if parsed <= 0:
        raise VicarError(f"VICAR {key} must be positive, got {parsed}")
    return parsed


def _optional_nonnegative_int(
    values: Mapping[str, str], key: str, *, default: int
) -> int:
    if key not in values:
        return default
    parsed = _parse_int(values[key], key)
    if parsed < 0:
        raise VicarError(f"VICAR {key} must be non-negative, got {parsed}")
    return parsed


def _optional_positive_int(values: Mapping[str, str], key: str, *, default: int) -> int:
    if key not in values:
        return default
    return _positive_int(values[key], key)


def _parse_int(value: str, key: str) -> int:
    try:
        return int(value)
    except ValueError as error:
        raise VicarError(f"VICAR {key} is not an integer: {value!r}") from error


def _optional_text(values: Mapping[str, str], key: str) -> str | None:
    value = values.get(key)
    return value.strip().upper() if value is not None else None


def _validate_optional_dimension(
    values: Mapping[str, str], key: str, expected: int
) -> None:
    if key not in values:
        return
    actual = _positive_int(values[key], key)
    if actual != expected:
        raise VicarError(
            f"invalid VICAR record geometry: {key}={actual}, expected {expected}"
        )
