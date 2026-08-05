"""Tests for normalization notebook imports and diagnostic helpers."""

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
from voyager_flyby.diagnostics.normalize import (
    normalization_timeline,
    sample_normalization_examples,
)
from voyager_flyby.stages.ingest import IngestStage
from voyager_flyby.stages.normalize import NormalizeStage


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


def insert_thresholds(
    connection: sqlite3.Connection,
    product_id: str,
    p01: float | None,
    p99: float | None,
) -> None:
    connection.execute(
        "INSERT INTO histogram_norm (product_id, p01, p99) VALUES (?, ?, ?)",
        (product_id, p01, p99),
    )


def populate_tables(connection: sqlite3.Connection) -> None:
    IngestStage().setup(connection)
    NormalizeStage().setup(connection)
    first_time = datetime(1980, 11, 1, tzinfo=UTC)
    rows = (
        ("B_TIE", first_time, 1),
        ("A_TIE", first_time, 1),
        ("C_FLAT", first_time + timedelta(days=1), 1),
        ("D_UNUSED", first_time + timedelta(days=2), 0),
        ("E_UNNORMALIZED", first_time + timedelta(days=3), 1),
        ("F_UNDATED", None, 1),
        ("G_INCOMPLETE", first_time + timedelta(days=4), 1),
    )
    for product_id, image_time, is_used in rows:
        insert_metadata(connection, product_id, image_time, is_used=is_used)
    insert_thresholds(connection, "B_TIE", 2.0, 22.0)
    insert_thresholds(connection, "A_TIE", 1.0, 11.0)
    insert_thresholds(connection, "C_FLAT", 5.0, 5.0)
    insert_thresholds(connection, "D_UNUSED", 0.0, 100.0)
    insert_thresholds(connection, "F_UNDATED", 1.0, 2.0)
    insert_thresholds(connection, "G_INCOMPLETE", None, 20.0)
    connection.commit()


def write_image(images_dir: Path, product_id: str, image: np.ndarray) -> None:
    images_dir.mkdir(parents=True, exist_ok=True)
    with (images_dir / f"{product_id}.pkl").open("wb") as stream:
        pickle.dump(image.astype(np.float32), stream, protocol=5)


def test_notebook_imports_as_marimo_application() -> None:
    module = importlib.import_module("analysis.notebook_normalize")

    assert isinstance(module.app, marimo.App)


def test_timeline_has_p99_dynamic_range_and_deterministic_tie_order(
    db_connection: sqlite3.Connection,
) -> None:
    populate_tables(db_connection)

    report = normalization_timeline(db_connection)

    assert [row.product_id for row in report.rows] == [
        "A_TIE",
        "B_TIE",
        "C_FLAT",
    ]
    assert [row.p99 for row in report.rows] == [11.0, 22.0, 5.0]
    assert [row.dynamic_range for row in report.rows] == [10.0, 20.0, 0.0]
    assert report.undated_count == 1
    assert report.incomplete_threshold_count == 1
    assert "1 normalized row(s) have no valid image time" in report.message
    assert "1 normalized row(s) have incomplete percentile" in report.message


def test_examples_are_deterministic_rescaled_caption_data_and_load_safe(
    db_connection: sqlite3.Connection,
    tmp_path: Path,
) -> None:
    populate_tables(db_connection)
    images_dir = tmp_path / "images"
    write_image(
        images_dir,
        "A_TIE",
        np.array([[0.0, 1.0], [6.0, 12.0]], dtype=np.float32),
    )
    write_image(
        images_dir,
        "B_TIE",
        np.full((2, 2), 2.0, dtype=np.float32),
    )

    first = sample_normalization_examples(
        db_connection, images_dir=images_dir, limit=2, seed=4
    )
    second = sample_normalization_examples(
        db_connection, images_dir=images_dir, limit=2, seed=4
    )
    complete = sample_normalization_examples(
        db_connection, images_dir=images_dir, limit=6, seed=4
    )

    assert [row.product_id for row in first.rows] == [
        row.product_id for row in second.rows
    ]
    assert len(first.rows) == 2
    by_product = {row.product_id: row for row in complete.rows}
    assert set(by_product) == {"A_TIE", "B_TIE", "C_FLAT"}
    a_example = by_product["A_TIE"]
    assert (a_example.p01, a_example.p99) == (1.0, 11.0)
    np.testing.assert_array_equal(
        a_example.rescaled_image,
        np.array([[0.0, 0.0], [0.5, 1.0]], dtype=np.float32),
    )
    b_example = by_product["B_TIE"]
    np.testing.assert_array_equal(
        b_example.rescaled_image,
        np.zeros((2, 2), dtype=np.float32),
    )
    missing = by_product["C_FLAT"]
    assert missing.raw_image is None
    assert missing.rescaled_image is None
    assert "C_FLAT.pkl" in missing.load_error
    assert "1 sampled image(s) could not be loaded" in complete.message


def test_missing_and_partial_schemas_return_explanations(
    db_connection: sqlite3.Connection,
) -> None:
    assert "image_metadata is missing" in normalization_timeline(db_connection).message
    assert (
        "image_metadata is missing"
        in sample_normalization_examples(db_connection).message
    )

    db_connection.execute(
        "CREATE TABLE image_metadata (product_id TEXT PRIMARY KEY, is_used INTEGER)"
    )
    db_connection.execute(
        "CREATE TABLE histogram_norm (product_id TEXT PRIMARY KEY, p99 REAL)"
    )

    assert "lacks" in normalization_timeline(db_connection).message
    assert "lacks" in sample_normalization_examples(db_connection).message


def test_empty_and_partially_loaded_tables_are_explanatory(
    db_connection: sqlite3.Connection,
) -> None:
    IngestStage().setup(db_connection)
    NormalizeStage().setup(db_connection)

    empty = normalization_timeline(db_connection)
    assert empty.rows == ()
    assert empty.message == "No QC-used normalized image rows are available."

    insert_metadata(
        db_connection,
        "NOT_NORMALIZED",
        datetime(1980, 11, 1, tzinfo=UTC),
        is_used=1,
    )
    db_connection.commit()
    partial = normalization_timeline(db_connection)
    assert partial.rows == ()
    assert partial.message == "No QC-used normalized image rows are available."


def test_example_limit_validation(db_connection: sqlite3.Connection) -> None:
    with pytest.raises(ValueError, match="non-negative"):
        sample_normalization_examples(db_connection, limit=-1)
