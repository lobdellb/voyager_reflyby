"""Decoder for the embedded VICAR images used by Voyager GEOMED products."""

from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray


class VicarError(ValueError):
    """The VICAR header or image payload is unsupported or unreadable."""


@dataclass(frozen=True)
class VicarHeader:
    lblsize: int
    recsize: int
    lines: int
    samples: int
    nbb: int
    format: str
    intfmt: str
    org: str


_ASSIGNMENT = re.compile(
    r"\b([A-Z][A-Z0-9_]*)\s*=\s*('(?:[^']*)'|\"(?:[^\"]*)\"|[^\s]+)"
)


def _assignments(text: str) -> dict[str, str]:
    return {key: raw.strip("\"'") for key, raw in _ASSIGNMENT.findall(text)}


def _required_int(values: dict[str, str], key: str) -> int:
    try:
        return int(values[key])
    except KeyError as error:
        raise VicarError(f"VICAR header is missing {key}") from error
    except ValueError as error:
        raise VicarError(f"invalid VICAR {key}: {values[key]!r}") from error


def parse_header(data: bytes) -> VicarHeader:
    prefix = data[:256].decode("ascii", errors="replace")
    prefix_values = _assignments(prefix)
    lblsize = _required_int(prefix_values, "LBLSIZE")
    if lblsize <= 0 or len(data) < lblsize:
        raise VicarError(
            f"VICAR header declares LBLSIZE={lblsize}, file has {len(data)} bytes"
        )
    values = _assignments(data[:lblsize].decode("ascii", errors="replace"))
    return VicarHeader(
        lblsize=lblsize,
        recsize=_required_int(values, "RECSIZE"),
        lines=_required_int(values, "NL"),
        samples=_required_int(values, "NS"),
        nbb=int(values.get("NBB", "0")),
        format=values.get("FORMAT", "").upper(),
        intfmt=values.get("INTFMT", "LOW").upper(),
        org=values.get("ORG", "BSQ").upper(),
    )


def decode(data: bytes) -> NDArray[np.float32]:
    header = parse_header(data)
    if header.format != "HALF":
        raise VicarError(f"unsupported VICAR FORMAT={header.format!r}")
    if header.org != "BSQ":
        raise VicarError(f"unsupported VICAR ORG={header.org!r}")
    if header.intfmt not in {"LOW", "HIGH"}:
        raise VicarError(f"unsupported VICAR INTFMT={header.intfmt!r}")
    if header.lines <= 0 or header.samples <= 0:
        raise VicarError("VICAR NL and NS must be positive")

    sample_bytes = header.samples * 2
    if header.recsize < header.nbb + sample_bytes:
        raise VicarError("VICAR RECSIZE is too small for NBB plus the declared samples")
    required = header.lblsize + header.lines * header.recsize
    if len(data) < required:
        raise VicarError(
            f"truncated VICAR image: needs {required} bytes, got {len(data)}"
        )

    dtype = np.dtype("<i2" if header.intfmt == "LOW" else ">i2")
    rows = np.empty((header.lines, header.samples), dtype=np.float32)
    for row in range(header.lines):
        start = header.lblsize + row * header.recsize + header.nbb
        stop = start + sample_bytes
        rows[row] = np.frombuffer(data[start:stop], dtype=dtype).astype(
            np.float32,
            copy=False,
        )
    return rows
