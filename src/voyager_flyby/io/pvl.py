import datetime
import re
from typing import Any, Dict, List, Optional


def parse_pvl_datetime(s: str) -> Optional[datetime.datetime]:
    s = s.strip().rstrip("Z")
    if s.upper() in ("N/A", "NULL", "NONE", "UNK", "UNKNOWN"):
        return None

    # Try standard ISO format
    try:
        dt = datetime.datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt
    except ValueError:
        pass

    # Try day of year format: YYYY-DOYT...
    # e.g., 1980-317T18:30:22.000
    match = re.match(r"^(\d{4})-(\d{3})T(\d{2}):(\d{2}):(\d{2})(?:\.(\d+))?$", s)
    if match:
        year, doy, hour, minute, second, fraction = match.groups()
        dt = datetime.datetime(
            int(year), 1, 1, int(hour), int(minute), int(second), tzinfo=datetime.timezone.utc
        )
        dt = dt + datetime.timedelta(days=int(doy) - 1)
        if fraction:
            micro = int(float(f"0.{fraction}") * 1000000)
            dt = dt.replace(microsecond=micro)
        return dt

    raise ValueError(f"Unknown datetime format: {s}")


def parse_pvl_value(val_str: str) -> Any:
    val_str = val_str.strip()
    if not val_str:
        return ""

    # Handle quoted strings
    if (val_str.startswith('"') and val_str.endswith('"')) or (
        val_str.startswith("'") and val_str.endswith("'")
    ):
        val_str = val_str[1:-1].strip()

    # If it is a null placeholder, return None immediately
    if val_str.upper() in ("N/A", "NULL", "NONE", "UNK", "UNKNOWN"):
        return None

    # Handle list/tuple
    if val_str.startswith("(") and val_str.endswith(")"):
        items = []
        for x in val_str[1:-1].split(","):
            items.append(parse_pvl_value(x))
        return items

    # Check for unit suffix, e.g., 15.0 <SEC>
    unit_match = re.match(r"^([\d.+\-eE]+)\s*<[^>]+>$", val_str)
    if unit_match:
        val_str = unit_match.group(1)

    # Check if integer
    if re.match(r"^[\+\-]?\d+$", val_str):
        return int(val_str)

    # Check if float
    if re.match(r"^[\+\-]?\d*\.\d+([eE][\+\-]?\d+)?$", val_str) or re.match(
        r"^[\+\-]?\d+[eE][\+\-]?\d+$", val_str
    ):
        return float(val_str)

    # Check if datetime
    try:
        return parse_pvl_datetime(val_str)
    except ValueError:
        pass

    return val_str


def parse_pvl(text: str) -> Dict[str, Any]:
    """
    Parses a PVL (Parameter Value Language) string into a nested dictionary.
    """
    # 1. Strip block comments /* ... */
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)

    # 2. Parse lines
    result: Dict[str, Any] = {}
    stack: List[Dict[str, Any]] = [result]

    for line in text.splitlines():
        line = line.strip()
        if not line or line == "END" or line == "END;":
            continue

        # Check for OBJECT or GROUP start
        obj_match = re.match(r"^(OBJECT|GROUP)\s*=\s*(\w+)$", line, re.IGNORECASE)
        if obj_match:
            obj_name = obj_match.group(2)
            new_obj: Dict[str, Any] = {}
            # Put the new object into the current context dict
            stack[-1][obj_name] = new_obj
            # Push onto stack as the active context
            stack.append(new_obj)
            continue

        # Check for OBJECT or GROUP end
        end_match = re.match(r"^(END_OBJECT|END_GROUP)\s*=\s*(\w+)$", line, re.IGNORECASE)
        if end_match:
            if len(stack) > 1:
                stack.pop()
            continue

        # Standard KEY = VALUE
        if "=" in line:
            parts = line.split("=", 1)
            key = parts[0].strip()
            val_str = parts[1].strip().rstrip(";")
            stack[-1][key] = parse_pvl_value(val_str)

    return result
