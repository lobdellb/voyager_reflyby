"""Parse PDS3 PVL text labels into plain Python dicts.

Wraps the `pvl` PyPI library and normalizes its output so the rest of the
codebase never sees pvl-specific types:

- nested PVL modules/groups/objects  -> plain dicts (a repeated key's values
  are collected into a list)
- Quantity (e.g. `15.360 <SECOND>`)  -> numeric value, unit dropped
- datetimes                          -> UTC-aware datetime.datetime
- everything else                    -> as parsed (str, int, float, list)

`"UNK"` values are left as the string "UNK"; callers that expect a datetime
must treat non-datetime values as unknown.
"""

import json
from datetime import UTC, date, datetime
from typing import Any

import pvl as _pvl
from pvl.collections import Quantity


def _normalize(value: Any) -> Any:
    if isinstance(value, Quantity):
        return _normalize(value.value)
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=UTC)
    if isinstance(value, dict):  # includes PVLModule / PVLGroup / PVLObject
        grouped: dict[str, list[Any]] = {}
        for key, val in value.items():  # OrderedMultiDict yields repeated keys individually
            grouped.setdefault(key, []).append(_normalize(val))
        return {k: vs[0] if len(vs) == 1 else vs for k, vs in grouped.items()}
    if isinstance(value, list | tuple | set):
        return [_normalize(v) for v in value]
    return value


def parse_label(data: bytes | str) -> dict[str, Any]:
    """Parse a PDS3 .LBL document into a normalized plain dict."""
    text = data.decode("ascii", errors="replace") if isinstance(data, bytes) else data
    return _normalize(_pvl.loads(text))


def to_json(label: dict[str, Any]) -> str:
    """Serialize a normalized label dict to JSON (datetimes as ISO-8601 strings)."""

    def default(obj: Any) -> Any:
        if isinstance(obj, datetime):
            return obj.isoformat()
        raise TypeError(f"not JSON-serializable: {type(obj)}")

    return json.dumps(label, default=default)
