"""PVL label parsing and normalization."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from typing import Any

import pvl

from voyager_flyby import config


class PVLError(ValueError):
    """A label is structurally invalid for this pipeline."""


def _json_safe(value: Any) -> Any:
    if hasattr(value, "value") and hasattr(value, "units"):
        return {
            "value": _json_safe(value.value),
            "units": str(value.units),
        }
    if isinstance(value, Mapping):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [_json_safe(item) for item in value]
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def normalize_unknown(value: Any) -> Any:
    """Normalize an exact PVL unknown sentinel to ``None``."""
    if value is None:
        return None
    if not isinstance(value, str):
        return value
    stripped = value.strip().strip("\"'").strip()
    sentinels = {sentinel.casefold() for sentinel in config.PVL_UNKNOWN_SENTINELS}
    if stripped.casefold() in sentinels:
        return None
    return value


def parse_datetime(value: Any, *, field: str = "IMAGE_TIME") -> datetime | None:
    """Parse a nullable PDS datetime and normalize it to UTC."""
    value = normalize_unknown(value)
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        parsed = datetime.combine(value, time.min)
    else:
        text = str(value).strip().strip("\"'")
        if text.endswith(("Z", "z")):
            text = f"{text[:-1]}+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            parsed = None
            raw = text.removesuffix("+00:00")
            for date_format in (
                "%Y-%jT%H:%M:%S.%f",
                "%Y-%jT%H:%M:%S",
                "%Y-%j",
            ):
                try:
                    parsed = datetime.strptime(raw, date_format)
                    break
                except ValueError:
                    continue
            if parsed is None:
                raise PVLError(f"invalid {field}: {value!r}") from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def parse_float(value: Any, *, field: str) -> float | None:
    """Parse a nullable numeric PVL field."""
    value = normalize_unknown(value)
    if value is None:
        return None
    if isinstance(value, Mapping) and "value" in value:
        value = value["value"]
    elif hasattr(value, "value"):
        value = value.value
    try:
        return float(value)
    except (TypeError, ValueError):
        raise PVLError(f"invalid {field}: {value!r}") from None


@dataclass(frozen=True)
class ParsedLabel:
    """Raw and typed views of one PVL label."""

    raw: dict[str, Any]

    def optional(self, field: str) -> Any:
        return normalize_unknown(self.raw.get(field))

    def required(self, field: str) -> Any:
        value = self.optional(field)
        if value is None:
            raise PVLError(f"missing required field {field}")
        return value

    def json(self) -> str:
        return json.dumps(self.raw, sort_keys=True, ensure_ascii=False)


def parse_label(content: bytes | str) -> ParsedLabel:
    """Parse PVL content while retaining its unnormalized values."""
    text = (
        content.decode("utf-8", errors="replace")
        if isinstance(content, bytes)
        else content
    )
    try:
        module = pvl.loads(text)
    except Exception as error:
        raise PVLError(f"could not parse PVL label: {error}") from error
    return ParsedLabel(_json_safe(module))
