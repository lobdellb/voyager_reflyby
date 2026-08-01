"""VICAR image decoder.

Dimensions and data offset come from the VICAR header (NL/NS/LBLSIZE/RECSIZE),
never from the PDS label's LINES/LINE_SAMPLES.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import BinaryIO

import numpy as np


def _parse_vicar_header(raw: bytes) -> dict[str, str]:
    """Parse key=value tokens from the VICAR label region."""
    # Labels are ASCII; stop at first null or use LBLSIZE once known
    text = raw.split(b"\0", 1)[0].decode("ascii", errors="replace")
    # Tokens are space-separated KEY=VALUE, VALUE may be quoted
    result: dict[str, str] = {}
    # Match KEY=VALUE where VALUE is 'quoted' or bare (no spaces)
    token_re = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)=('[^']*'|[^\s]+)")
    for m in token_re.finditer(text):
        key, val = m.group(1), m.group(2)
        if val.startswith("'") and val.endswith("'"):
            val = val[1:-1]
        result[key] = val
    return result


def read_vicar_header(data: bytes) -> dict[str, str]:
    """Read VICAR header keys from the start of an .IMG blob.

    Requires at least enough bytes to see LBLSIZE (first record is typically
    512+ bytes of label). We initially read a probe of up to 256 bytes to get
    LBLSIZE, then re-parse the full label region.
    """
    if len(data) < 40:
        raise ValueError("VICAR image too short to contain a header")
    # LBLSIZE is usually near the start: LBLSIZE=xxxx
    probe = _parse_vicar_header(data[: min(len(data), 2048)])
    if "LBLSIZE" not in probe:
        raise ValueError("VICAR header missing LBLSIZE")
    lblsize = int(probe["LBLSIZE"])
    if lblsize <= 0 or lblsize > len(data):
        raise ValueError(f"invalid LBLSIZE={lblsize} for data length {len(data)}")
    return _parse_vicar_header(data[:lblsize])


def decode_vicar(data: bytes) -> np.ndarray:
    """Decode a VICAR .IMG byte blob to float32 array of shape (NL, NS).

    Raises ValueError if the header is unreadable or data is truncated relative
    to what the header declares.
    """
    header = read_vicar_header(data)
    for key in ("NL", "NS", "LBLSIZE", "RECSIZE"):
        if key not in header:
            raise ValueError(f"VICAR header missing {key}")

    nl = int(header["NL"])
    ns = int(header["NS"])
    lblsize = int(header["LBLSIZE"])
    recsize = int(header["RECSIZE"])
    fmt = header.get("FORMAT", "HALF").upper()
    org = header.get("ORG", "BSQ").upper()
    # INTFMT / REALFMT: Voyager GEOMED is typically high-endian HALF
    intfmt = header.get("INTFMT", "HIGH").upper()
    reafmt = header.get("REALFMT", "IEEE").upper()

    if org != "BSQ":
        raise ValueError(f"unsupported VICAR ORG={org}")

    # Some files store only image lines after label without full RECSIZE padding
    # per the classic layout: binary data starts at LBLSIZE, length NL*NS*itemsize
    # Prefer RECSIZE * NL when RECSIZE matches item width * NS
    if len(data) < lblsize:
        raise ValueError(f"VICAR truncated: file has {len(data)} bytes, LBLSIZE={lblsize}")

    dtype: np.dtype
    itemsize: int
    if fmt in ("BYTE", "UB"):
        dtype = np.dtype(np.uint8)
        itemsize = 1
    elif fmt in ("HALF", "WORD"):
        endian = ">" if intfmt in ("HIGH", "BE", "IEEE") else "<"
        dtype = np.dtype(f"{endian}i2")
        itemsize = 2
    elif fmt in ("FULL", "LONG"):
        endian = ">" if intfmt in ("HIGH", "BE", "IEEE") else "<"
        dtype = np.dtype(f"{endian}i4")
        itemsize = 4
    elif fmt == "REAL":
        endian = ">" if reafmt in ("IEEE", "HIGH", "RIEEE") else "<"
        # RIEEE is sometimes used for VAX; treat IEEE as big-endian float32
        if reafmt in ("IEEE", "HIGH"):
            endian = ">"
        dtype = np.dtype(f"{endian}f4")
        itemsize = 4
    else:
        raise ValueError(f"unsupported VICAR FORMAT={fmt}")

    row_bytes = ns * itemsize
    # Data region: either tightly packed NL * NS * itemsize after LBLSIZE,
    # or NL records of RECSIZE starting after LBLSIZE.
    data_region = data[lblsize:]

    if recsize == row_bytes or recsize == 0:
        needed = nl * row_bytes
        if len(data_region) < needed:
            raise ValueError(
                f"VICAR truncated relative to header: need {needed} image bytes, "
                f"have {len(data_region)} (NL={nl} NS={ns} itemsize={itemsize})"
            )
        flat = np.frombuffer(data_region[:needed], dtype=dtype)
        array = flat.reshape((nl, ns)).astype(np.float32)
        return array

    # Record-oriented: each line may have padding to RECSIZE
    if recsize < row_bytes:
        raise ValueError(f"RECSIZE={recsize} smaller than row bytes {row_bytes}")
    needed = nl * recsize
    if len(data_region) < needed:
        # Fall back to tightly packed if that fits (some GEOMED edge cases)
        tight = nl * row_bytes
        if len(data_region) >= tight:
            flat = np.frombuffer(data_region[:tight], dtype=dtype)
            return flat.reshape((nl, ns)).astype(np.float32)
        raise ValueError(
            f"VICAR truncated relative to header: need {needed} bytes of records, "
            f"have {len(data_region)} (NL={nl} RECSIZE={recsize})"
        )

    rows = []
    for i in range(nl):
        start = i * recsize
        chunk = data_region[start : start + row_bytes]
        rows.append(np.frombuffer(chunk, dtype=dtype))
    array = np.stack(rows, axis=0).astype(np.float32)
    return array


def decode_vicar_file(path: Path | str | BinaryIO) -> np.ndarray:
    """Decode from a filesystem path or binary file object."""
    if hasattr(path, "read"):
        data = path.read()  # type: ignore[union-attr]
        if isinstance(data, str):
            data = data.encode("latin-1")
        return decode_vicar(data)
    with open(path, "rb") as f:
        return decode_vicar(f.read())


def build_vicar_bytes(
    array: np.ndarray,
    *,
    format: str = "HALF",
    extra_labels: dict[str, str] | None = None,
) -> bytes:
    """Build a minimal VICAR blob for tests.

    `array` is cast to the storage format (default int16 HALF, big-endian).
    """
    nl, ns = array.shape
    if format == "HALF":
        itemsize = 2
        pixels = np.asarray(array, dtype=">i2").tobytes()
        fmt_line = "FORMAT='HALF'"
        intfmt = "INTFMT='HIGH'"
    elif format == "BYTE":
        itemsize = 1
        pixels = np.asarray(array, dtype=np.uint8).tobytes()
        fmt_line = "FORMAT='BYTE'"
        intfmt = "INTFMT='HIGH'"
    elif format == "REAL":
        itemsize = 4
        pixels = np.asarray(array, dtype=">f4").tobytes()
        fmt_line = "FORMAT='REAL'"
        intfmt = "REALFMT='IEEE'"
    else:
        raise ValueError(format)

    recsize = ns * itemsize
    # Build label, pad to multiple of recsize (or min 512)
    parts = [
        "LBLSIZE=",  # filled later
        f" FORMAT={fmt_line.split('=')[1]}",
        " TYPE='IMAGE'",
        " BUFSIZ=20480",
        " DIM=3",
        " EOL=0",
        f" RECSIZE={recsize}",
        " ORG='BSQ'",
        f" NL={nl}",
        f" NS={ns}",
        " NB=1",
        f" N1={ns}",
        f" N2={nl}",
        " N3=1",
        " N4=0",
        " NBB=0",
        " NLB=0",
        f" {intfmt}",
    ]
    if extra_labels:
        for k, v in extra_labels.items():
            parts.append(f" {k}={v}")

    # First pass with placeholder LBLSIZE
    body = "".join(parts[1:])
    # LBLSIZE must be first system label
    # Iterate to stable size padded to recsize
    lblsize = max(recsize, 512)
    while True:
        label = f"LBLSIZE={lblsize}" + body
        label_bytes = label.encode("ascii")
        pad = lblsize - len(label_bytes)
        if pad < 0:
            # bump to next multiple of recsize
            lblsize = ((len(label_bytes) // recsize) + 1) * recsize
            continue
        label_bytes = label_bytes + b" " * pad
        break

    return label_bytes + pixels
