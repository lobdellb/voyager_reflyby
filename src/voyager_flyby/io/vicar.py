"""Decode the image plane in a VICAR file."""

from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray


class VICARError(ValueError):
    """A VICAR file cannot be decoded safely."""


@dataclass(frozen=True)
class VICARHeader:
    label_size: int
    record_size: int
    lines: int
    samples: int
    bands: int
    binary_prefix_bytes: int
    binary_header_records: int
    organization: str
    sample_format: str
    integer_format: str
    real_format: str


def _label_value(label: str, key: str) -> str | None:
    pattern = rf"(?<![A-Z0-9_]){re.escape(key)}\s*=\s*(?:'([^']*)'|([^\s]+))"
    match = re.search(pattern, label, flags=re.IGNORECASE)
    if match is None:
        return None
    return (match.group(1) if match.group(1) is not None else match.group(2)).strip()


def _required_int(label: str, key: str) -> int:
    value = _label_value(label, key)
    if value is None:
        raise VICARError(f"VICAR header is missing {key}")
    try:
        return int(value)
    except ValueError:
        raise VICARError(f"invalid VICAR {key}: {value!r}") from None


def parse_header(content: bytes) -> VICARHeader:
    """Parse the VICAR system label at the front of *content*."""
    prefix = content[:1024].decode("ascii", errors="replace")
    label_size_match = re.search(r"\bLBLSIZE\s*=\s*(\d+)", prefix)
    if label_size_match is None:
        raise VICARError("VICAR header is missing LBLSIZE")
    label_size = int(label_size_match.group(1))
    if label_size <= 0 or len(content) < label_size:
        raise VICARError(
            f"VICAR label is truncated: LBLSIZE={label_size}, bytes={len(content)}"
        )
    label = content[:label_size].decode("ascii", errors="replace")
    return VICARHeader(
        label_size=label_size,
        record_size=_required_int(label, "RECSIZE"),
        lines=_required_int(label, "NL"),
        samples=_required_int(label, "NS"),
        bands=int(_label_value(label, "NB") or 1),
        binary_prefix_bytes=int(_label_value(label, "NBB") or 0),
        binary_header_records=int(_label_value(label, "NLB") or 0),
        organization=(_label_value(label, "ORG") or "BSQ").upper(),
        sample_format=(_label_value(label, "FORMAT") or "").upper(),
        integer_format=(_label_value(label, "INTFMT") or "HIGH").upper(),
        real_format=(_label_value(label, "REALFMT") or "IEEE").upper(),
    )


def _sample_dtype(header: VICARHeader) -> np.dtype:
    byte_order = "<" if header.integer_format in {"LOW", "LSB"} else ">"
    if header.sample_format == "BYTE":
        return np.dtype("u1")
    if header.sample_format == "HALF":
        return np.dtype(f"{byte_order}i2")
    if header.sample_format == "FULL":
        return np.dtype(f"{byte_order}i4")
    if header.sample_format in {"REAL", "DOUB"}:
        if header.real_format not in {"IEEE", "RIEEE"}:
            raise VICARError(
                f"unsupported VICAR REALFMT {header.real_format!r} "
                f"for FORMAT {header.sample_format!r}"
            )
        real_order = "<" if header.real_format == "RIEEE" else ">"
        size = "f4" if header.sample_format == "REAL" else "f8"
        return np.dtype(f"{real_order}{size}")
    raise VICARError(f"unsupported VICAR FORMAT {header.sample_format!r}")


def decode_image(content: bytes) -> NDArray[np.float32]:
    """Decode a single-band BSQ VICAR image and cast it to float32."""
    header = parse_header(content)
    if header.lines <= 0 or header.samples <= 0:
        raise VICARError(
            f"invalid VICAR dimensions NL={header.lines}, NS={header.samples}"
        )
    if header.bands != 1 or header.organization != "BSQ":
        raise VICARError(
            f"only one-band BSQ VICAR images are supported; "
            f"got NB={header.bands}, ORG={header.organization!r}"
        )
    dtype = _sample_dtype(header)
    sample_bytes = header.samples * dtype.itemsize
    if header.binary_prefix_bytes + sample_bytes > header.record_size:
        raise VICARError("VICAR record is too short for its binary prefix and samples")
    data_offset = header.label_size + header.binary_header_records * header.record_size
    expected_size = data_offset + header.lines * header.record_size
    if len(content) < expected_size:
        raise VICARError(
            f"VICAR payload is truncated: expected at least {expected_size} bytes "
            f"from its header, got {len(content)}"
        )
    image = np.empty((header.lines, header.samples), dtype=np.float32)
    for line in range(header.lines):
        record_start = data_offset + line * header.record_size
        samples_start = record_start + header.binary_prefix_bytes
        samples_end = samples_start + sample_bytes
        row = np.frombuffer(
            content[samples_start:samples_end],
            dtype=dtype,
            count=header.samples,
        )
        image[line] = row.astype(np.float32, copy=False)
    return image
