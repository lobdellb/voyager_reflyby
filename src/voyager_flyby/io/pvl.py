"""Parse the subset of PDS3 PVL used by Voyager image labels.

The parser deliberately keeps two views of a label.  :attr:`PvlLabel.raw`
contains JSON-serializable values suitable for archival in ``pvl_json``;
access through :meth:`PvlLabel.get` additionally normalizes configured unknown
sentinels to ``None``.  This separation lets ingest retain what the label said
without turning values such as ``UNK`` into invented timestamps or numbers.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import IO, Any

from voyager_flyby import config

type JsonScalar = str | int | float | bool | None
type JsonValue = JsonScalar | list[JsonValue] | dict[str, JsonValue]

_INTEGER = re.compile(r"^[+-]?\d+$")
_FLOAT = re.compile(r"^[+-]?(?:\d+\.\d*|\.\d+|\d+)(?:[Ee][+-]?\d+)?$")
_NUMBER_WITH_UNITS = re.compile(
    r"^([+-]?(?:\d+\.\d*|\.\d+|\d+)(?:[Ee][+-]?\d+)?)"
    r"(?:\s*<[^<>]+>)?$"
)
_CONTAINER_START = {"GROUP", "OBJECT"}
_CONTAINER_END = {"END_GROUP", "END_OBJECT"}


class PvlError(ValueError):
    """Base class for label parsing and conversion failures."""


class PvlParseError(PvlError):
    """Raised when label structure cannot be parsed."""


class PvlValueError(PvlError):
    """Raised when a present, non-sentinel value has an invalid type."""


class MissingRequiredFieldError(PvlError):
    """Raised when a required keyword is absent or unknown."""


@dataclass(slots=True)
class PvlLabel:
    """A parsed label with preserved raw and normalized field access."""

    raw: dict[str, JsonValue]

    def get(self, field: str) -> JsonValue | None:
        """Return a top-level value, normalizing an exact unknown sentinel."""
        value = self.raw.get(field.upper())
        return None if _is_unknown(value) else value

    def require(self, field: str) -> JsonValue:
        """Return a required value or raise for absence/unknown sentinel."""
        value = self.get(field)
        if value is None:
            raise MissingRequiredFieldError(f"missing required PVL field: {field}")
        return value

    def require_fields(
        self, fields: Iterable[str] = config.PVL_REQUIRED_FIELDS
    ) -> PvlLabel:
        """Validate required fields and return this label for fluent use."""
        for field in fields:
            self.require(field)
        return self

    def get_datetime(self, field: str) -> datetime | None:
        """Return a present PVL timestamp as an aware UTC ``datetime``."""
        value = self.get(field)
        if value is None:
            return None
        if not isinstance(value, str):
            raise PvlValueError(f"invalid {field}: {value!r}")

        text = value.strip()
        iso_text = f"{text[:-1]}+00:00" if text.upper().endswith("Z") else text
        try:
            parsed = datetime.fromisoformat(iso_text)
        except ValueError:
            parsed = _parse_ordinal_datetime(text, field)

        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC)

    def get_float(self, field: str) -> float | None:
        """Return the numeric part of a present PVL scalar as ``float``."""
        value = self.get(field)
        if value is None:
            return None
        if isinstance(value, bool):
            raise PvlValueError(f"invalid {field}: {value!r}")
        if isinstance(value, int | float):
            return float(value)
        if not isinstance(value, str):
            raise PvlValueError(f"invalid {field}: {value!r}")

        match = _NUMBER_WITH_UNITS.fullmatch(value.strip())
        if match is None:
            raise PvlValueError(f"invalid {field}: {value!r}")
        try:
            return float(match.group(1))
        except ValueError as error:  # Defensive: the regex admits float syntax only.
            raise PvlValueError(f"invalid {field}: {value!r}") from error

    def to_json(self, **kwargs: Any) -> str:
        """Serialize the preserved raw mapping for storage in SQLite."""
        return json.dumps(self.raw, **kwargs)


def parse_label(source: str | bytes | IO[str] | IO[bytes]) -> PvlLabel:
    """Parse label text or a text/binary stream without closing the stream.

    Required fields are intentionally validated separately.  Ingest must first
    inspect ``INSTRUMENT_NAME`` to skip non-ISS labels, then call
    :meth:`PvlLabel.require_fields` for labels that enter the pipeline.
    """
    root: dict[str, JsonValue] = {}
    stack: list[tuple[str, dict[str, JsonValue]]] = []
    current = root

    for statement in _logical_statements(_source_lines(source)):
        if statement.upper() == "END":
            break
        if "=" not in statement:
            raise PvlParseError(f"expected KEY = VALUE statement: {statement!r}")

        raw_key, raw_value = statement.split("=", 1)
        key = raw_key.strip().upper()
        if not key:
            raise PvlParseError(f"empty keyword in statement: {statement!r}")

        if key in _CONTAINER_START:
            name_value = _parse_value(raw_value.strip())
            if not isinstance(name_value, str) or not name_value:
                raise PvlParseError(f"invalid {key} name: {raw_value!r}")
            name = name_value.upper()
            child: dict[str, JsonValue] = {}
            _store_value(current, name, child)
            stack.append((name, current))
            current = child
            continue

        if key in _CONTAINER_END:
            if not stack:
                raise PvlParseError(f"unexpected {key}")
            expected_name, parent = stack.pop()
            closing_name = _parse_value(raw_value.strip())
            if (
                not isinstance(closing_name, str)
                or closing_name.upper() != expected_name
            ):
                raise PvlParseError(
                    f"{key} name {closing_name!r} does not match {expected_name!r}"
                )
            current = parent
            continue

        _store_value(current, key, _parse_value(raw_value.strip()))

    if stack:
        raise PvlParseError(f"unclosed PVL container: {stack[-1][0]}")
    return PvlLabel(root)


def _source_lines(source: str | bytes | IO[str] | IO[bytes]) -> Iterable[str]:
    if isinstance(source, bytes):
        return source.decode("ascii").splitlines()
    if isinstance(source, str):
        return source.splitlines()

    def decoded_lines() -> Iterable[str]:
        for line in source:
            if isinstance(line, bytes):
                try:
                    yield line.decode("ascii")
                except UnicodeDecodeError as error:
                    raise PvlParseError("PVL label is not ASCII text") from error
            else:
                yield line

    return decoded_lines()


def _logical_statements(lines: Iterable[str]) -> Iterable[str]:
    chunks: list[str] = []
    block_comment = False
    quote: str | None = None
    parens = braces = 0

    for original_line in lines:
        line, block_comment = _remove_comments(original_line, block_comment)
        if not line.strip() and not chunks:
            continue
        chunks.append(line.strip())
        quote, parens, braces = _balance(line, quote, parens, braces)
        if quote is None and parens == 0 and braces == 0:
            statement = " ".join(chunks).strip()
            chunks.clear()
            if statement:
                yield statement

    if block_comment:
        raise PvlParseError("unterminated PVL comment")
    if chunks or quote is not None or parens or braces:
        raise PvlParseError("unterminated PVL statement")


def _remove_comments(line: str, in_comment: bool) -> tuple[str, bool]:
    result: list[str] = []
    index = 0
    quote: str | None = None
    while index < len(line):
        if in_comment:
            end = line.find("*/", index)
            if end < 0:
                return "".join(result), True
            index = end + 2
            in_comment = False
            continue

        char = line[index]
        if quote is not None:
            result.append(char)
            if char == quote:
                quote = None
            index += 1
            continue
        if char in {'"', "'"}:
            quote = char
            result.append(char)
            index += 1
            continue
        if line.startswith("/*", index):
            in_comment = True
            index += 2
            continue
        result.append(char)
        index += 1
    return "".join(result), in_comment


def _balance(
    text: str, quote: str | None, parens: int, braces: int
) -> tuple[str | None, int, int]:
    for char in text:
        if quote is not None:
            if char == quote:
                quote = None
            continue
        if char in {'"', "'"}:
            quote = char
        elif char == "(":
            parens += 1
        elif char == ")":
            parens -= 1
        elif char == "{":
            braces += 1
        elif char == "}":
            braces -= 1
        if parens < 0 or braces < 0:
            raise PvlParseError("unbalanced PVL collection delimiters")
    return quote, parens, braces


def _parse_value(text: str) -> JsonValue:
    if not text:
        raise PvlParseError("missing PVL value")
    if text[0] in "({":
        expected = ")" if text[0] == "(" else "}"
        if text[-1] != expected:
            raise PvlParseError(f"unterminated PVL collection: {text!r}")
        inner = text[1:-1].strip()
        return [] if not inner else [_parse_value(item) for item in _split_items(inner)]
    if text[0] in {'"', "'"}:
        if len(text) < 2 or text[-1] != text[0]:
            raise PvlParseError(f"unterminated quoted PVL value: {text!r}")
        return text[1:-1]
    if _INTEGER.fullmatch(text):
        return int(text)
    if _FLOAT.fullmatch(text):
        return float(text)
    return text


def _split_items(text: str) -> list[str]:
    items: list[str] = []
    start = 0
    quote: str | None = None
    parens = braces = 0
    for index, char in enumerate(text):
        if quote is not None:
            if char == quote:
                quote = None
            continue
        if char in {'"', "'"}:
            quote = char
        elif char == "(":
            parens += 1
        elif char == ")":
            parens -= 1
        elif char == "{":
            braces += 1
        elif char == "}":
            braces -= 1
        elif char == "," and parens == 0 and braces == 0:
            item = text[start:index].strip()
            if not item:
                raise PvlParseError(f"empty item in PVL collection: {text!r}")
            items.append(item)
            start = index + 1
    final = text[start:].strip()
    if not final:
        raise PvlParseError(f"empty item in PVL collection: {text!r}")
    items.append(final)
    return items


def _store_value(mapping: dict[str, JsonValue], key: str, value: JsonValue) -> None:
    existing = mapping.get(key)
    if existing is None:
        mapping[key] = value
    elif isinstance(existing, list):
        existing.append(value)
    else:
        mapping[key] = [existing, value]


def _is_unknown(value: JsonValue | None) -> bool:
    if not isinstance(value, str):
        return False
    candidate = value.strip().strip("\"'").strip().casefold()
    sentinels = {sentinel.casefold() for sentinel in config.PVL_UNKNOWN_SENTINELS}
    return candidate in sentinels


def _parse_ordinal_datetime(text: str, field: str) -> datetime:
    ordinal_text = text[:-1] if text.upper().endswith("Z") else text
    for date_format in ("%Y-%jT%H:%M:%S.%f", "%Y-%jT%H:%M:%S"):
        try:
            return datetime.strptime(ordinal_text, date_format).replace(tzinfo=UTC)
        except ValueError:
            continue
    raise PvlValueError(f"invalid {field}: {text!r}")
