import pytest

from voyager_flyby.db import get_connection, init_db


@pytest.fixture
def db_conn():
    """
    Provides an in-memory SQLite connection with the database schema initialized.
    """
    conn = get_connection(":memory:")
    init_db(conn)
    yield conn
    conn.close()
