"""Tests for CoG notebook imports and diagnostic helpers."""

from __future__ import annotations

import importlib
import pickle
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import marimo
import numpy as np
import pytest

from voyager_flyby import config
from voyager_flyby.diagnostics.cog import cog_timeline, sample_cog_thumbnails
from voyager_flyby.stages.cog import CogStage
from voyager_flyby.stages.ingest import IngestStage


def insert_metadata(
    connection: sqlite3.Connection,
    product_id: str,
    image_time: datetime | None,
    *,
    is_used: int | None,
) -> None:
    connection.execute(
        """
        INSERT INTO image_metadata (
          product_id, instrument_name, image_time, pvl_json, is_used
        ) VALUES (?, ?, ?, '{}', ?)
        """,
        (product_id, config.INSTRUMENT_NA, image_time, is_used),
    )


def insert_cog(
    connection: sqlite3.Connection,
    product_id: str,
    values: tuple[float | None, float | None, float | None, float | None],
) -> None:
    connection.execute(
        "INSERT INTO image_cog VALUES (?, ?, ?, ?, ?)",
        (product_id, *values),
    )


def populate_tables(connection: sqlite3.Connection) -> None:
    IngestStage().setup(connection)
    CogStage().setup(connection)
    start = datetime(1980, 11, 1, tzinfo=UTC)
    rows = (
        ("B_TIE", start, 1),
        ("A_TIE", start, 1),
        ("C_MIDDLE", start + timedelta(days=1), 1),
        ("H_LATE", start + timedelta(days=2), 1),
        ("I_LAST", start + timedelta(days=3), 1),
        ("D_UNUSED", start + timedelta(days=4), 0),
        ("E_NO_COG", start + timedelta(days=5), 1),
        ("F_UNDATED", None, 1),
        ("G_INCOMPLETE", start + timedelta(days=6), 1),
    )
    for product_id, image_time, is_used in rows:
        insert_metadata(connection, product_id, image_time, is_used=is_used)
    values = {
        "A_TIE": (10.0, 20.0, 3.0, 10.0),
        "B_TIE": (11.0, 21.0, 4.0, 11.0),
        "C_MIDDLE": (12.0, 22.0, 5.0, 12.0),
        "H_LATE": (13.0, 23.0, 6.0, 13.0),
        "I_LAST": (14.0, 24.0, 7.0, 14.0),
        "D_UNUSED": (50.0, 50.0, 50.0, 50.0),
        "F_UNDATED": (15.0, 25.0, 8.0, 15.0),
        "G_INCOMPLETE": (None, None, None, None),
    }
    for product_id, diagnostics in values.items():
        insert_cog(connection, product_id, diagnostics)
    connection.commit()


def write_image(images_dir: Path, product_id: str, value: float) -> None:
    images_dir.mkdir(parents=True, exist_ok=True)
    with (images_dir / f"{product_id}.pkl").open("wb") as stream:
        pickle.dump(np.full((4, 4), value, dtype=np.float32), stream, protocol=5)


def test_notebook_imports_as_marimo_application() -> None:
    module = importlib.import_module("analysis.notebook_cog")

    assert isinstance(module.app, marimo.App)


def test_timeline_contains_all_raw_diagnostics_in_stable_order(
    db_connection: sqlite3.Connection,
) -> None:
    populate_tables(db_connection)

    report = cog_timeline(db_connection)

    assert [row.product_id for row in report.rows] == [
        "A_TIE",
        "B_TIE",
        "C_MIDDLE",
        "H_LATE",
        "I_LAST",
    ]
    assert [row.cog_row for row in report.rows] == [10.0, 11.0, 12.0, 13.0, 14.0]
    assert [row.cog_col for row in report.rows] == [20.0, 21.0, 22.0, 23.0, 24.0]
    assert [row.cog_spread_px for row in report.rows] == [3.0, 4.0, 5.0, 6.0, 7.0]
    assert [row.cog_edge_dist_px for row in report.rows] == [
        10.0,
        11.0,
        12.0,
        13.0,
        14.0,
    ]
    assert report.undated_count == 1
    assert report.incomplete_count == 1
    assert "1 CoG row(s) have no valid image time" in report.message
    assert "1 CoG row(s) have incomplete diagnostics" in report.message


def test_thumbnail_selection_spans_timeline_and_loads_safely(
    db_connection: sqlite3.Connection,
    tmp_path: Path,
) -> None:
    populate_tables(db_connection)
    images_dir = tmp_path / "images"
    for index, product_id in enumerate(("A_TIE", "C_MIDDLE", "H_LATE", "I_LAST")):
        write_image(images_dir, product_id, float(index))

    first = sample_cog_thumbnails(db_connection, images_dir=images_dir, limit=3)
    second = sample_cog_thumbnails(db_connection, images_dir=images_dir, limit=3)
    complete = sample_cog_thumbnails(db_connection, images_dir=images_dir, limit=16)

    assert [row.point.product_id for row in first.rows] == [
        "A_TIE",
        "C_MIDDLE",
        "I_LAST",
    ]
    assert [row.point.product_id for row in second.rows] == [
        row.point.product_id for row in first.rows
    ]
    by_product = {row.point.product_id: row for row in complete.rows}
    assert set(by_product) == {"A_TIE", "B_TIE", "C_MIDDLE", "H_LATE", "I_LAST"}
    assert by_product["A_TIE"].point.cog_row == 10.0
    assert by_product["A_TIE"].point.cog_col == 20.0
    assert by_product["A_TIE"].image.dtype == np.float32
    assert by_product["B_TIE"].image is None
    assert "B_TIE.pkl" in by_product["B_TIE"].load_error
    assert "1 sampled image(s) could not be loaded" in complete.message


def test_missing_and_partial_schemas_return_explanations(
    db_connection: sqlite3.Connection,
) -> None:
    assert "image_metadata is missing" in cog_timeline(db_connection).message
    assert "image_metadata is missing" in sample_cog_thumbnails(db_connection).message

    db_connection.execute(
        "CREATE TABLE image_metadata (product_id TEXT PRIMARY KEY, is_used INTEGER)"
    )
    db_connection.execute(
        "CREATE TABLE image_cog (product_id TEXT PRIMARY KEY, cog_row REAL)"
    )

    assert "lacks" in cog_timeline(db_connection).message
    assert "lacks" in sample_cog_thumbnails(db_connection).message


def test_empty_and_partially_loaded_tables_are_explanatory(
    db_connection: sqlite3.Connection,
) -> None:
    IngestStage().setup(db_connection)
    CogStage().setup(db_connection)

    empty = cog_timeline(db_connection)
    assert empty.rows == ()
    assert empty.message == "No QC-used CoG rows are available."

    insert_metadata(
        db_connection,
        "NO_COG",
        datetime(1980, 11, 1, tzinfo=UTC),
        is_used=1,
    )
    db_connection.commit()
    partial = cog_timeline(db_connection)
    assert partial.rows == ()
    assert partial.message == "No QC-used CoG rows are available."


def test_thumbnail_limit_validation(db_connection: sqlite3.Connection) -> None:
    with pytest.raises(ValueError, match="non-negative"):
        sample_cog_thumbnails(db_connection, limit=-1)
