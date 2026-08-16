"""Crash-safe writes for cache artifacts."""

from __future__ import annotations

import json
import os
import pickle
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any


def _temporary_path(destination: Path) -> Path:
    destination.parent.mkdir(parents=True, exist_ok=True)
    file_descriptor, temporary_name = tempfile.mkstemp(
        dir=destination.parent,
        prefix=f".{destination.name}.",
        suffix=".tmp",
    )
    os.close(file_descriptor)
    return Path(temporary_name)


def atomic_write_bytes(destination: str | Path, content: bytes) -> None:
    """Write bytes completely before atomically replacing *destination*."""
    destination = Path(destination)
    temporary = _temporary_path(destination)
    try:
        temporary.write_bytes(content)
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)


def atomic_write_text(
    destination: str | Path, content: str, *, encoding: str = "utf-8"
) -> None:
    """Write text completely before atomically replacing *destination*."""
    atomic_write_bytes(destination, content.encode(encoding))


def atomic_write_json(destination: str | Path, content: Mapping[str, Any]) -> None:
    """Serialize JSON deterministically and atomically."""
    atomic_write_text(
        destination,
        json.dumps(content, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
    )


def atomic_pickle(destination: str | Path, value: Any) -> None:
    """Write a protocol-5 pickle and atomically replace *destination*."""
    destination = Path(destination)
    temporary = _temporary_path(destination)
    try:
        with temporary.open("wb") as stream:
            pickle.dump(value, stream, protocol=5)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
