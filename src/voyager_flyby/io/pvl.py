"""PVL label parsing with explicit unknown-value handling."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

import pvl
from pvl.collections import Quantity

from voyager_flyby import config


class PvlError(ValueError):
    """Raised when a PDS label cannot provide structurally valid metadata."""


@dataclass(frozen=True)
class ParsedLabel:
    """A parsed PVL label plus stable access and serialization helpers."""

    module: Mapping[str, Any]

    def raw_value(self, keyword: str) -> Any | None:
        wanted = keyword.casefold()
        for key, value in self.module.items():
            if str(key).casefold() == wanted:
                return value
        return None

    def value(self, keyword: str) -> Any | None:
        return normalize_unknown(self.raw_value(keyword))

    def json(self) -> str:
        return json.dumps(_jsonable(self.module), sort_keys=True)


def normalize_unknown(value: Any | None) -> Any | None:
    """Map only exact configured sentinel strings to ``None``."""

    if isinstance(value, str):
        normalized = value.strip().strip("\"'").casefold()
        if normalized in {item.casefold() for item in config.PVL_UNKNOWN_SENTINELS}:
            return None
    return value


def parse_label(text: str | bytes) -> ParsedLabel:
    """Parse a complete PDS PVL label."""

    if isinstance(text, bytes):
        try:
            text = text.decode("ascii")
        except UnicodeDecodeError as error:
            raise PvlError("PVL label is not ASCII") from error
    try:
        module = pvl.loads(text)
    except Exception as error:
        raise PvlError(f"unparseable PVL label: {error}") from error
    return ParsedLabel(module)


def required_string(label: ParsedLabel, keyword: str) -> str:
    value = label.value(keyword)
    if value is None:
        raise PvlError(f"missing required PVL field {keyword}")
    if not isinstance(value, str):
        raise PvlError(f"PVL field {keyword} must be a string, got {value!r}")
    return value


def optional_string(label: ParsedLabel, keyword: str) -> str | None:
    value = label.value(keyword)
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return str(value)


def optional_datetime(label: ParsedLabel, keyword: str) -> datetime | None:
    value = label.value(keyword)
    if value is None:
        return None
    if isinstance(value, datetime):
        result = value
    elif isinstance(value, date):
        result = datetime.combine(value, datetime.min.time())
    elif isinstance(value, str):
        candidate = value.strip()
        if candidate.endswith("Z"):
            candidate = f"{candidate[:-1]}+00:00"
        try:
            result = datetime.fromisoformat(candidate)
        except ValueError as error:
            raise PvlError(f"invalid {keyword}: {value!r}") from error
    else:
        raise PvlError(f"invalid {keyword}: {value!r}")
    if result.tzinfo is None:
        result = result.replace(tzinfo=UTC)
    return result.astimezone(UTC)


def optional_float(label: ParsedLabel, keyword: str) -> float | None:
    value = label.value(keyword)
    if value is None:
        return None
    if isinstance(value, Quantity):
        value = value.value
    try:
        return float(value)
    except (TypeError, ValueError) as error:
        raise PvlError(f"invalid {keyword}: {value!r}") from error


def _jsonable(value: Any) -> Any:
    if isinstance(value, Quantity):
        return {"value": _jsonable(value.value), "units": value.units}
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Mapping):
        result: dict[str, Any] = {}
        for key, item in value.items():
            json_value = _jsonable(item)
            string_key = str(key)
            if string_key not in result:
                result[string_key] = json_value
            else:
                previous = result[string_key]
                if not isinstance(previous, list):
                    previous = [previous]
                    result[string_key] = previous
                previous.append(json_value)
        return result
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)
