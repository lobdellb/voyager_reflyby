"""Minimal VICAR BSQ image decoder for Voyager GEOMED products."""

from __future__ import annotations

import re
from typing import Any

import numpy as np


class VicarError(ValueError):
    """A VICAR image cannot be decoded safely."""


_TOKEN = re.compile(r"([A-Z][A-Z0-9_]*)\s*=\s*('(?:[^']|'')*'|[^\s]+)")


def parse_system_label(data: bytes) -> dict[str, Any]:
    prefix = data[:128].decode("ascii", errors="replace")
    match = re.search(r"LBLSIZE\s*=\s*(\d+)", prefix)
    if not match:
        raise VicarError("missing VICAR LBLSIZE")
    label_size = int(match.group(1))
    if label_size <= 0 or label_size > len(data):
        raise VicarError(f"invalid VICAR LBLSIZE {label_size}")
    text = data[:label_size].decode("ascii", errors="strict")
    values: dict[str, Any] = {"LBLSIZE": label_size}
    for key, raw in _TOKEN.findall(text):
        raw = raw.strip()
        if raw.startswith("'") and raw.endswith("'"):
            values[key] = raw[1:-1].replace("''", "'")
            continue
        try:
            values[key] = int(raw)
        except ValueError:
            try:
                values[key] = float(raw)
            except ValueError:
                values[key] = raw
    return values


def _dtype(label: dict[str, Any]) -> np.dtype:
    sample_format = str(label.get("FORMAT", "")).upper()
    integer_format = str(label.get("INTFMT", "HIGH")).upper()
    real_format = str(label.get("REALFMT", "IEEE")).upper()
    byte_order = "<" if integer_format in {"LOW", "LSB"} else ">"
    if sample_format == "BYTE":
        return np.dtype("u1")
    if sample_format == "HALF":
        return np.dtype(f"{byte_order}i2")
    if sample_format == "FULL":
        return np.dtype(f"{byte_order}i4")
    if sample_format == "REAL":
        if real_format not in {"IEEE", "RIEEE"}:
            raise VicarError(f"unsupported REALFMT {real_format!r}")
        real_order = "<" if real_format == "RIEEE" else ">"
        return np.dtype(f"{real_order}f4")
    raise VicarError(f"unsupported VICAR FORMAT {sample_format!r}")


def decode(data: bytes) -> np.ndarray:
    """Decode a single-band VICAR image and return float32 pixels."""
    label = parse_system_label(data)
    organization = str(label.get("ORG", "BSQ")).upper()
    bands = int(label.get("NB", label.get("N3", 1)))
    lines = int(label.get("NL", label.get("N2", 0)))
    samples = int(label.get("NS", label.get("N1", 0)))
    if organization != "BSQ" or bands != 1:
        raise VicarError(
            f"only single-band BSQ is supported, got ORG={organization}, NB={bands}"
        )
    if lines <= 0 or samples <= 0:
        raise VicarError(f"invalid VICAR dimensions {lines}x{samples}")

    dtype = _dtype(label)
    label_size = int(label["LBLSIZE"])
    record_size = int(label.get("RECSIZE", samples * dtype.itemsize))
    binary_header_records = int(label.get("NLB", 0))
    binary_prefix_bytes = int(label.get("NBB", 0))
    row_bytes = samples * dtype.itemsize
    if record_size < binary_prefix_bytes + row_bytes:
        raise VicarError("VICAR RECSIZE is smaller than one image record")
    image_offset = label_size + binary_header_records * record_size
    required_size = image_offset + lines * record_size
    if len(data) < required_size:
        raise VicarError(
            f"truncated VICAR image: need {required_size} bytes, got {len(data)}"
        )

    image = np.empty((lines, samples), dtype=np.float32)
    for row in range(lines):
        start = image_offset + row * record_size + binary_prefix_bytes
        image[row] = np.frombuffer(data, dtype=dtype, count=samples, offset=start)
    return image
