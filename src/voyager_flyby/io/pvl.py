"""PDS3 PVL parsing and typed metadata extraction."""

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
    """A label could not be parsed or did not contain a valid typed value."""


@dataclass(frozen=True)
class ParsedLabel:
    module: Mapping[str, Any]
    json_text: str

    def get(self, key: str) -> Any | None:
        return nullable_value(self.module.get(key))


def nullable_value(value: Any) -> Any | None:
    if value is None:
        return None
    if isinstance(value, str):
        stripped = value.strip().strip("\"'").strip()
        sentinels = {item.casefold() for item in config.PVL_UNKNOWN_SENTINELS}
        if stripped.casefold() in sentinels:
            return None
    return value


def _jsonable(value: Any) -> Any:
    if isinstance(value, Quantity):
        return {"value": _jsonable(value.value), "units": value.units}
    if isinstance(value, Mapping):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, str | int | float | bool) or value is None:
        return value
    return str(value)


def parse(text: str | bytes) -> ParsedLabel:
    try:
        if isinstance(text, bytes):
            text = text.decode("utf-8", errors="strict")
        module = pvl.loads(text)
    except Exception as error:
        raise PvlError(f"invalid PVL label: {error}") from error
    return ParsedLabel(
        module=module,
        json_text=json.dumps(_jsonable(module), sort_keys=True),
    )


def require_text(label: ParsedLabel, key: str) -> str:
    value = label.get(key)
    if value is None:
        raise PvlError(f"missing required field {key}")
    if not isinstance(value, str):
        raise PvlError(f"{key} must be text, got {type(value).__name__}")
    return value


def optional_text(label: ParsedLabel, key: str) -> str | None:
    value = label.get(key)
    if value is None:
        return None
    return str(value)


def optional_datetime(label: ParsedLabel, key: str) -> datetime | None:
    value = label.get(key)
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        raw = str(value).strip()
        if raw.endswith("Z"):
            raw = f"{raw[:-1]}+00:00"
        try:
            parsed = datetime.fromisoformat(raw)
        except ValueError as error:
            raise PvlError(f"invalid {key}: {value!r}") from error
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def optional_float(label: ParsedLabel, key: str) -> float | None:
    value = label.get(key)
    if value is None:
        return None
    if isinstance(value, Quantity):
        value = value.value
    try:
        return float(value)
    except (TypeError, ValueError) as error:
        raise PvlError(f"invalid {key}: {value!r}") from error
