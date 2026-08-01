"""Minimal PDS3 PVL label parser.

Normalizes unknown sentinels to None. Sufficient for Voyager ISS GEOMED labels.
"""

from __future__ import annotations

import re
from typing import Any

from voyager_flyby.config import PVL_UNKNOWN_SENTINELS

_SENTINEL_SET = {s.upper() for s in PVL_UNKNOWN_SENTINELS}

# keyword = value  (value may be quoted, bare, parenthesized, or with units)
_ASSIGN_RE = re.compile(
    r"^(?P<key>[A-Za-z_][A-Za-z0-9_]*)\s*=\s*(?P<val>.*)$",
)


def _strip_units(raw: str) -> str:
    """Remove trailing PDS units like '<SECOND>'."""
    return re.sub(r"\s*<[^>]+>\s*$", "", raw).strip()


def _unquote(raw: str) -> str:
    raw = raw.strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
        return raw[1:-1]
    return raw


def _is_sentinel(value: str) -> bool:
    return value.strip().upper() in _SENTINEL_SET


def normalize_value(raw: str | None) -> Any:
    """Normalize a raw PVL value string to a Python object.

    - Unknown sentinels (UNK, UNKNOWN, N/A, NULL) → None (case-insensitive)
    - Quoted strings → unquoted str (sentinel check after unquote)
    - Integers / floats when the whole token parses
    - Otherwise plain string
    """
    if raw is None:
        return None
    text = _strip_units(raw.strip())
    if not text:
        return None

    # Parenthesized tuple: keep as string list-ish raw for pvl_json fidelity;
    # for simple single-element we still store the string form.
    if text.startswith("(") and text.endswith(")"):
        inner = text[1:-1].strip()
        if _is_sentinel(_unquote(inner)):
            return None
        return text  # keep composite values as-is

    unquoted = _unquote(text)
    if _is_sentinel(unquoted):
        return None

    # Numeric?
    try:
        if re.fullmatch(r"[+-]?\d+", unquoted):
            return int(unquoted)
        if re.fullmatch(r"[+-]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?", unquoted):
            return float(unquoted)
    except ValueError:
        pass

    return unquoted


def parse_pvl(text: str) -> dict[str, Any]:
    """Parse a PDS3 label text into a flat keyword → value dict.

    Multi-line string values (opening quote without close on same line) are
    accumulated until a closing quote. Object/Group structures are ignored
    (keywords still collected flat — sufficient for ISS GEOMED labels).
    """
    result: dict[str, Any] = {}
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if not stripped or stripped.startswith("/*"):
            # skip comments / blank; handle block comments crudely
            if stripped.startswith("/*") and "*/" not in stripped:
                i += 1
                while i < len(lines) and "*/" not in lines[i]:
                    i += 1
            i += 1
            continue
        if stripped.startswith("END") and (stripped == "END" or stripped.startswith("END ")):
            break
        if stripped.upper() in ("END_OBJECT", "END_GROUP") or stripped.upper().startswith(
            ("OBJECT", "GROUP", "END_OBJECT", "END_GROUP")
        ):
            # Still try assignment form for END_OBJECT = FOO etc.
            if "=" not in stripped:
                i += 1
                continue

        m = _ASSIGN_RE.match(stripped)
        if not m:
            i += 1
            continue

        key = m.group("key")
        val_part = m.group("val").strip()

        # Multi-line quoted string
        if val_part.startswith('"') and not _quoted_complete(val_part):
            parts = [val_part]
            i += 1
            while i < len(lines):
                parts.append(lines[i])
                if '"' in lines[i]:
                    # check if now complete
                    joined = "\n".join(parts)
                    if _quoted_complete(joined.strip()):
                        val_part = joined.strip()
                        break
                i += 1
            else:
                val_part = "\n".join(parts).strip()

        result[key] = normalize_value(val_part)
        i += 1

    return result


def _quoted_complete(s: str) -> bool:
    """True if s is a fully closed double-quoted string (possibly with units)."""
    s = s.strip()
    s = _strip_units(s)
    if not s.startswith('"'):
        return True
    # count unescaped quotes
    return s.endswith('"') and s.count('"') >= 2


def get_field(pvl: dict[str, Any], key: str, default: Any = None) -> Any:
    """Fetch a field; missing key returns default (None)."""
    if key not in pvl:
        return default
    return pvl[key]
