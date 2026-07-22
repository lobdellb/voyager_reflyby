"""PVL label parsing and ingest field extraction."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

import pvl


class PvlError(ValueError):
    """A label is malformed or missing required ingest metadata."""


def _jsonable(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if hasattr(value, "value") and hasattr(value, "units"):
        return {"value": _jsonable(value.value), "units": str(value.units)}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def parse(text: bytes | str) -> dict[str, Any]:
    """Parse PVL into a JSON-serializable dictionary."""
    if isinstance(text, bytes):
        text = text.decode("ascii")
    try:
        module = pvl.loads(text)
    except Exception as error:
        raise PvlError(f"invalid PVL: {error}") from error
    return _jsonable(module)


def required(label: Mapping[str, Any], key: str) -> Any:
    try:
        value = label[key]
    except KeyError as error:
        raise PvlError(f"missing required PVL field {key}") from error
    if value is None or value == "":
        raise PvlError(f"empty required PVL field {key}")
    return value


def parse_utc(value: Any, key: str = "timestamp") -> datetime:
    if isinstance(value, datetime):
        result = value
    else:
        text = str(value).strip().removesuffix("Z")
        try:
            result = datetime.fromisoformat(text)
        except ValueError as error:
            raise PvlError(f"invalid {key}: {value!r}") from error
    if result.tzinfo is None:
        result = result.replace(tzinfo=UTC)
    return result.astimezone(UTC)


def quantity_seconds(value: Any) -> float:
    if isinstance(value, Mapping) and "value" in value:
        units = str(value.get("units", "SECOND")).upper()
        if units not in {"SECOND", "SECONDS", "S"}:
            raise PvlError(f"unsupported exposure duration unit: {units}")
        value = value["value"]
    elif isinstance(value, (list, tuple)) and len(value) == 2:
        value, units = value
        if str(units).upper() not in {"SECOND", "SECONDS", "S"}:
            raise PvlError(f"unsupported exposure duration unit: {units}")
    try:
        return float(value)
    except (TypeError, ValueError) as error:
        raise PvlError(f"invalid exposure duration: {value!r}") from error
