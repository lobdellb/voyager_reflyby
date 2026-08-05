import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from voyager_flyby.db import connect


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    """Path for a test's isolated SQLite database."""
    return tmp_path / "cache" / "voyager.sqlite"


@pytest.fixture
def db_connection(db_path: Path) -> Iterator[sqlite3.Connection]:
    """Open a fresh database that is closed after the test."""
    connection = connect(db_path)
    try:
        yield connection
    finally:
        connection.close()
