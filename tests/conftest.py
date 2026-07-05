import pytest
from pathlib import Path
import tempfile
import shutil

@pytest.fixture(autouse=True)
def mock_cache_paths(monkeypatch):
    """
    Ensure all tests run with isolated SQLite cache and image directories
    so we don't clobber the user's real database.
    """
    temp_dir = tempfile.mkdtemp(prefix="voyager_test_")
    base_path = Path(temp_dir)
    db_path = base_path / "cache.sqlite"
    file_dir = base_path / "images"
    
    import voyager_flyby.cache as cache
    import voyager_flyby.stages as stages
    monkeypatch.setattr(cache, "DB_PATH", db_path)
    monkeypatch.setattr(cache, "FILE_CACHE_DIR", file_dir)
    monkeypatch.setattr(stages, "BYPASS_DEPENDENCY_VERIFICATION", True)
    
    yield
    
    shutil.rmtree(temp_dir, ignore_errors=True)

@pytest.fixture
def init_db(mock_cache_paths):
    """
    Setup the SQLite schema specifically for tests that need it.
    """
    import voyager_flyby.cache as cache
    cache.init_cache()
    return cache.get_db_connection()
