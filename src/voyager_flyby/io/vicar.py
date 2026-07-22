"""Decode VICAR image files (as found in VGISS GEOMED products) to numpy arrays.

Deliberately minimal and strict: it supports exactly the format the Voyager
GEOMED products use (one ASCII label record, band-sequential 16-bit
little-endian signed integers, no binary prefixes and no EOL labels) and
raises on anything else — per the fail-hard error-handling rule, an
unexpected file should stop the run, not limp through.
"""

import re

import numpy as np

_LBLSIZE_RE = re.compile(rb"^LBLSIZE\s*=\s*(\d+)")
_ITEM_RE = re.compile(r"(\w+)=('[^']*'|\S+)")


class VicarError(ValueError):
    pass


def _parse_header(text: str) -> dict[str, str]:
    return {k: v.strip("'") for k, v in _ITEM_RE.findall(text)}


def decode_image(data: bytes) -> np.ndarray:
    """Decode a VICAR file's pixel data as float32, shape (NL, NS)."""
    m = _LBLSIZE_RE.match(data[:100])
    if not m:
        raise VicarError("not a VICAR file: no leading LBLSIZE")
    lblsize = int(m.group(1))
    header = _parse_header(data[:lblsize].decode("ascii", errors="replace"))

    def require(key: str, expected: set[str]) -> str:
        val = header.get(key)
        if val not in expected:
            raise VicarError(f"unsupported VICAR {key}={val!r} (expected one of {expected})")
        return val

    require("FORMAT", {"HALF"})
    require("INTFMT", {"LOW"})
    require("ORG", {"BSQ"})
    require("EOL", {"0"})
    for key in ("NB", "N3"):
        if key in header and header[key] != "1":
            raise VicarError(f"unsupported VICAR {key}={header[key]!r} (expected 1 band)")
    for key in ("NLB", "NBB"):
        if header.get(key, "0") != "0":
            raise VicarError(f"unsupported VICAR {key}={header[key]!r} (expected 0)")

    nl, ns = int(header["NL"]), int(header["NS"])
    nbytes = nl * ns * 2
    pixels = data[lblsize : lblsize + nbytes]
    if len(pixels) != nbytes:
        raise VicarError(f"truncated VICAR file: wanted {nbytes} pixel bytes, got {len(pixels)}")
    return np.frombuffer(pixels, dtype="<i2").reshape(nl, ns).astype(np.float32)
