"""Parse the subset of PVL used by Voyager PDS labels.

The parsed mapping is JSON serializable so ingest can preserve a complete label.
Typed access is deliberately separate: unknown sentinels remain visible in the
stored mapping but become ``None`` when callers retrieve them through this API.
"""

from __future__ import annotations

import warnings
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, time
from typing import Any

with warnings.catch_warnings():
    warnings.filterwarnings("ignore", category=PendingDeprecationWarning)
    import pvl
    from pvl.collections import Quantity
    from pvl.decoder import OmniDecoder
    from pvl.parser import OmniParser

from voyager_flyby.config import PVL_UNKNOWN_SENTINELS

type JsonScalar = str | int | float | bool | None
type JsonValue = JsonScalar | list[JsonValue] | dict[str, JsonValue]
type ParsedLabel = dict[str, JsonValue]
type QuantityValue = tuple[float, str | None]


class PVLParseError(ValueError):
    """Raised when label text cannot be parsed as PVL."""


class _StringDatetimeDecoder(OmniDecoder):
    """Keep date/time lexemes as strings for lossless JSON-oriented storage."""

    def decode_simple_value(self, value: str) -> object:
        if value.casefold() == "null":
            return value
        return super().decode_simple_value(value)

    def decode_datetime(self, value: str) -> str:
        super().decode_datetime(value)
        return value


def parse_label(data: str | bytes) -> ParsedLabel:
    """Parse PVL text into a complete, JSON-serializable mapping.

    Repeated keywords are represented as a list in source order. PVL quantities
    are represented as ``{"value": ..., "units": ...}`` dictionaries. Unknown
    sentinels are intentionally not changed here; use :func:`get_value` for the
    normalized view.
    """

    if not isinstance(data, (str, bytes)):
        raise TypeError("PVL label data must be str or bytes")

    try:
        with warnings.catch_warnings():
            warnings.filterwarnings(
                "ignore", category=DeprecationWarning, module=r"pvl\.parser"
            )
            parser = OmniParser(decoder=_StringDatetimeDecoder())
            module = pvl.loads(data, parser=parser)
    except Exception as exc:
        raise PVLParseError(f"invalid PVL label: {exc}") from exc
    if parser.errors:
        lines = ", ".join(str(line) for line in parser.errors)
        raise PVLParseError(f"invalid PVL label: missing value on line(s) {lines}")

    return _mapping_to_json(module)


def is_unknown(value: object) -> bool:
    """Return whether *value* exactly names a configured unknown sentinel."""

    if not isinstance(value, str):
        return False
    normalized = _strip_matching_quotes(value.strip()).strip().casefold()
    return normalized in {sentinel.casefold() for sentinel in PVL_UNKNOWN_SENTINELS}


def get_value(label: Mapping[str, Any], *path: str) -> Any | None:
    """Safely retrieve a nested keyword and normalize unknowns to ``None``.

    Each path component names one mapping level, for example
    ``get_value(label, "IMAGE", "LINES")``. A missing component returns
    ``None`` rather than raising ``KeyError``.
    """

    if not path:
        raise ValueError("at least one PVL keyword is required")

    value: Any = label
    for keyword in path:
        if not isinstance(keyword, str) or not keyword:
            raise ValueError("PVL keyword path components must be non-empty strings")
        if not isinstance(value, Mapping):
            return None
        value = value.get(keyword)
        if value is None:
            return None

    return None if is_unknown(value) else value


def get_text(label: Mapping[str, Any], *path: str) -> str | None:
    """Retrieve a nullable text value, rejecting present non-text values."""

    value = get_value(label, *path)
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"PVL keyword {_path_name(path)} is not text: {value!r}")
    return value


def parse_timestamp(value: object, *, field_name: str = "value") -> datetime | None:
    """Parse a present PVL timestamp and return an aware UTC datetime."""

    if value is None or is_unknown(value):
        return None

    parsed: object = value
    if isinstance(value, str):
        timestamp = _strip_matching_quotes(value.strip()).strip()
        try:
            parsed = OmniDecoder().decode_datetime(timestamp)
        except ValueError as exc:
            raise ValueError(f"invalid {field_name} timestamp: {value!r}") from exc

    if not isinstance(parsed, datetime):
        raise ValueError(f"invalid {field_name} timestamp: {value!r}")

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def get_datetime(label: Mapping[str, Any], *path: str) -> datetime | None:
    """Retrieve a nullable PVL timestamp as an aware UTC datetime."""

    return parse_timestamp(get_value(label, *path), field_name=_path_name(path))


def parse_numeric(value: object, *, field_name: str = "value") -> float | None:
    """Extract a nullable numeric value, discarding any PVL unit annotation."""

    quantity = _parse_quantity(value, field_name=field_name)
    return None if quantity is None else quantity[0]


def get_number(label: Mapping[str, Any], *path: str) -> float | None:
    """Retrieve a nullable numeric keyword as ``float``."""

    return parse_numeric(get_value(label, *path), field_name=_path_name(path))


def get_quantity(label: Mapping[str, Any], *path: str) -> QuantityValue | None:
    """Retrieve a nullable numeric keyword as ``(value, units)``."""

    return _parse_quantity(get_value(label, *path), field_name=_path_name(path))


def _parse_quantity(value: object, *, field_name: str) -> QuantityValue | None:
    if value is None or is_unknown(value):
        return None
    if isinstance(value, bool):
        raise ValueError(f"invalid {field_name} numeric value: {value!r}")
    if isinstance(value, (int, float)):
        return float(value), None
    if isinstance(value, Mapping) and set(value) == {"value", "units"}:
        raw_number = value["value"]
        raw_units = value["units"]
        if (
            isinstance(raw_number, bool)
            or not isinstance(raw_number, (int, float))
            or not isinstance(raw_units, str)
        ):
            raise ValueError(f"invalid {field_name} numeric value: {value!r}")
        return float(raw_number), raw_units
    if isinstance(value, Quantity):
        try:
            return float(value.value), str(value.units)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"invalid {field_name} numeric value: {value!r}") from exc
    if isinstance(value, str):
        candidate = _strip_matching_quotes(value.strip()).strip()
        try:
            parsed = pvl.loads(f"VALUE = {candidate}\nEND\n")["VALUE"]
        except Exception as exc:
            raise ValueError(f"invalid {field_name} numeric value: {value!r}") from exc
        if parsed == value or isinstance(parsed, str):
            raise ValueError(f"invalid {field_name} numeric value: {value!r}")
        return _parse_quantity(parsed, field_name=field_name)
    raise ValueError(f"invalid {field_name} numeric value: {value!r}")


def _mapping_to_json(mapping: Mapping[str, Any]) -> ParsedLabel:
    entries = list(mapping.items())
    counts = Counter(key for key, _ in entries)
    result: ParsedLabel = {}
    repeated: dict[str, list[JsonValue]] = {}

    for key, value in entries:
        converted = _to_json_value(value)
        if counts[key] == 1:
            result[str(key)] = converted
        else:
            repeated.setdefault(str(key), []).append(converted)

    result.update(repeated)
    return result


def _to_json_value(value: Any) -> JsonValue:
    if isinstance(value, Mapping):
        return _mapping_to_json(value)
    if isinstance(value, Quantity):
        return {
            "value": _to_json_value(value.value),
            "units": str(value.units),
        }
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, (list, tuple)):
        return [_to_json_value(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return [_to_json_value(item) for item in sorted(value, key=repr)]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise PVLParseError(f"unsupported parsed PVL value: {value!r}")


def _strip_matching_quotes(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
        return value[1:-1]
    return value


def _path_name(path: Sequence[str]) -> str:
    return ".".join(path) if path else "value"
