"""Minimal VICAR image decoder driven by the embedded VICAR header."""

from __future__ import annotations

import io
import re
from typing import Any, BinaryIO

import numpy as np
from numpy.typing import NDArray


class VicarError(ValueError):
    """Raised when a VICAR image is structurally unreadable."""


_LABEL_SIZE_RE = re.compile(rb"\bLBLSIZE\s*=\s*(\d+)")
_VALUE_RE = re.compile(
    r"\b([A-Za-z][A-Za-z0-9_]*)\s*=\s*"
    r"(?:'([^']*)'|\"([^\"]*)\"|([^\s]+))"
)


def parse_vicar_header(raw: bytes) -> dict[str, Any]:
    """Parse scalar values from an embedded VICAR header."""

    try:
        text = raw.decode("ascii")
    except UnicodeDecodeError as error:
        raise VicarError("VICAR header is not ASCII") from error

    header: dict[str, Any] = {}
    for match in _VALUE_RE.finditer(text):
        key = match.group(1).upper()
        quoted = match.group(2) if match.group(2) is not None else match.group(3)
        token = quoted if quoted is not None else match.group(4)
        header[key] = _parse_scalar(token, quoted is not None)
    return header


def decode_vicar(
    source: BinaryIO | bytes,
) -> tuple[NDArray[np.float32], dict[str, Any]]:
    """Decode a single-band VICAR image to a float32 NumPy array."""

    stream = io.BytesIO(source) if isinstance(source, bytes) else source
    prefix = stream.read(512)
    match = _LABEL_SIZE_RE.search(prefix)
    if match is None:
        raise VicarError("VICAR header has no LBLSIZE")
    label_size = int(match.group(1))
    if label_size < len(prefix):
        header_raw = prefix[:label_size]
        buffered_after_label = prefix[label_size:]
    else:
        remainder = stream.read(label_size - len(prefix))
        if len(remainder) != label_size - len(prefix):
            raise VicarError("VICAR header is truncated")
        header_raw = prefix + remainder
        buffered_after_label = b""

    header = parse_vicar_header(header_raw)
    nl = _positive_int(header, "NL")
    ns = _positive_int(header, "NS")
    record_size = _positive_int(header, "RECSIZE")
    nbb = _nonnegative_int(header, "NBB", default=0)
    nlb = _nonnegative_int(header, "NLB", default=0)
    bands = _positive_int(header, "NB", default=1)
    organization = str(header.get("ORG", "BSQ")).upper()
    if organization != "BSQ" or bands != 1:
        raise VicarError(
            f"only single-band BSQ VICAR images are supported, got "
            f"ORG={organization!r}, NB={bands}"
        )

    dtype = _sample_dtype(header)
    minimum_record_size = nbb + ns * dtype.itemsize
    if record_size < minimum_record_size:
        raise VicarError(
            f"RECSIZE={record_size} is too small for NBB={nbb}, NS={ns}, dtype={dtype}"
        )

    binary_header_bytes = nlb * record_size
    if len(buffered_after_label) >= binary_header_bytes:
        buffered_image = buffered_after_label[binary_header_bytes:]
    else:
        remaining_skip = binary_header_bytes - len(buffered_after_label)
        skipped = stream.read(remaining_skip)
        if len(skipped) != remaining_skip:
            raise VicarError("VICAR binary headers are truncated")
        buffered_image = b""

    expected_bytes = nl * record_size
    image_bytes = buffered_image[:expected_bytes]
    image_bytes += stream.read(expected_bytes - len(image_bytes))
    if len(image_bytes) != expected_bytes:
        raise VicarError(
            f"VICAR image is truncated: expected {expected_bytes} data bytes, "
            f"got {len(image_bytes)}"
        )

    try:
        view = np.ndarray(
            shape=(nl, ns),
            dtype=dtype,
            buffer=image_bytes,
            offset=nbb,
            strides=(record_size, dtype.itemsize),
        )
    except (TypeError, ValueError) as error:
        raise VicarError(f"invalid VICAR byte layout: {error}") from error
    return np.asarray(view, dtype=np.float32), header


def _parse_scalar(token: str, quoted: bool) -> Any:
    if quoted:
        return token
    cleaned = token.rstrip(",")
    try:
        return int(cleaned)
    except ValueError:
        try:
            return float(cleaned)
        except ValueError:
            return cleaned


def _positive_int(
    header: dict[str, Any],
    key: str,
    *,
    default: int | None = None,
) -> int:
    if key not in header:
        if default is not None:
            return default
        raise VicarError(f"VICAR header has no {key}")
    try:
        value = int(header[key])
    except (TypeError, ValueError) as error:
        raise VicarError(f"invalid VICAR {key}: {header[key]!r}") from error
    if value <= 0:
        raise VicarError(f"VICAR {key} must be positive, got {value}")
    return value


def _nonnegative_int(
    header: dict[str, Any],
    key: str,
    *,
    default: int,
) -> int:
    if key not in header:
        return default
    try:
        value = int(header[key])
    except (TypeError, ValueError) as error:
        raise VicarError(f"invalid VICAR {key}: {header[key]!r}") from error
    if value < 0:
        raise VicarError(f"VICAR {key} must be nonnegative, got {value}")
    return value


def _sample_dtype(header: dict[str, Any]) -> np.dtype[Any]:
    sample_format = str(header.get("FORMAT", "")).upper()
    kinds: dict[str, tuple[str, int]] = {
        "BYTE": ("u", 1),
        "HALF": ("i", 2),
        "FULL": ("i", 4),
        "REAL": ("f", 4),
        "DOUB": ("f", 8),
    }
    if sample_format not in kinds:
        raise VicarError(f"unsupported VICAR FORMAT={sample_format!r}")
    kind, size = kinds[sample_format]
    if size == 1:
        return np.dtype(f"{kind}{size}")

    format_key = "REALFMT" if kind == "f" else "INTFMT"
    byte_format = str(header.get(format_key, "")).upper()
    if kind == "f":
        byte_orders = {"IEEE": ">", "RIEEE": "<"}
    else:
        byte_orders = {"HIGH": ">", "LOW": "<"}
    if byte_format not in byte_orders:
        raise VicarError(
            f"unsupported VICAR {format_key}={byte_format!r} "
            f"for FORMAT={sample_format!r}"
        )
    return np.dtype(f"{byte_orders[byte_format]}{kind}{size}")
