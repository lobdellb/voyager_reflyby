from __future__ import annotations

import json

import pytest

from voyager_flyby import config, db


@pytest.fixture(autouse=True)
def isolated_paths(tmp_path, monkeypatch):
    paths = {
        "DB_PATH": tmp_path / "cache.sqlite",
        "IMAGES_DIR": tmp_path / "images",
        "EXTERNAL_DIR": tmp_path / "external",
        "SOURCE_FILES_DIR": tmp_path / "sources",
        "SATURN_BAD_IMAGES_JSON": tmp_path / "bad.json",
        "INGEST_EXCLUSIONS_JSON": tmp_path / "ingest_exclusions.json",
        "OUTPUT_DIR": tmp_path / "output",
    }
    for name, path in paths.items():
        monkeypatch.setattr(config, name, path)
    paths["SOURCE_FILES_DIR"].mkdir()
    paths["SATURN_BAD_IMAGES_JSON"].write_text("[]\n", encoding="utf-8")
    paths["INGEST_EXCLUSIONS_JSON"].write_text("{}\n", encoding="utf-8")
    return paths


@pytest.fixture
def connection():
    connection = db.connect()
    yield connection
    connection.close()


@pytest.fixture
def bad_products():
    def write(*product_ids: str):
        config.SATURN_BAD_IMAGES_JSON.write_text(
            json.dumps(list(product_ids)), encoding="utf-8"
        )

    return write
