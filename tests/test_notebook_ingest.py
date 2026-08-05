"""Tests for ingest notebook queries, sampling, and import safety."""

from __future__ import annotations

import pickle
from datetime import datetime, timedelta
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import numpy as np
import pytest

from voyager_flyby import config
from voyager_flyby.db import connect
from voyager_flyby.diagnostics.ingest import (
    CLOSEST_APPROACH,
    METADATA_COLUMNS,
    category_counts,
    closest_approach_thumbnails,
    load_ingest_diagnostics,
    random_thumbnails,
    unexpected_shapes,
)
from voyager_flyby.stages.ingest import IMAGE_METADATA_SCHEMA


def test_notebook_module_imports_without_opening_the_database() -> None:
    notebook_path = Path(__file__).parents[1] / "src/analysis/notebook_ingest.py"
    spec = spec_from_file_location("notebook_ingest", notebook_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot import notebook from {notebook_path}")
    module = module_from_spec(spec)

    spec.loader.exec_module(module)

    assert module.app is not None


def test_missing_and_empty_metadata_have_explanatory_results(tmp_path: Path) -> None:
    missing_connection = connect(":memory:")

    missing = load_ingest_diagnostics(
        missing_connection,
        images_dir=tmp_path,
    )

    assert missing.message == (
        "Ingest metadata is not available yet. Run the ingest stage first."
    )
    assert missing.target_counts == ()

    empty_connection = connect(":memory:")
    empty_connection.execute(IMAGE_METADATA_SCHEMA)

    empty = load_ingest_diagnostics(empty_connection, images_dir=tmp_path)

    assert empty.message is not None
    assert "empty" in empty.message
    assert tuple(row.column for row in empty.null_counts) == METADATA_COLUMNS
    assert all(row.null_count == 0 for row in empty.null_counts)
    assert empty.random_thumbnails == ()
    assert empty.closest_approach_thumbnails == ()


def test_incomplete_metadata_schema_returns_explanation(tmp_path: Path) -> None:
    connection = connect(":memory:")
    connection.execute("CREATE TABLE image_metadata (product_id TEXT PRIMARY KEY)")

    diagnostics = load_ingest_diagnostics(connection, images_dir=tmp_path)

    assert diagnostics.message is not None
    assert "incomplete" in diagnostics.message
    assert "instrument_name" in diagnostics.message
    assert diagnostics.shape_counts == ()


def test_helpers_build_every_ingest_view_deterministically(tmp_path: Path) -> None:
    connection = _populated_connection()
    _write_image(tmp_path, "A", 1.0)
    _write_image(tmp_path, "B", 2.0)
    _write_image(tmp_path, "C", 3.0)

    diagnostics = load_ingest_diagnostics(
        connection,
        images_dir=tmp_path,
        sample_size=4,
        random_seed=23,
    )

    assert diagnostics.message is None
    assert [(row.value, row.image_count) for row in diagnostics.target_counts] == [
        ("SATURN", 2),
        ("IAPETUS", 1),
        (None, 1),
    ]
    assert [(row.value, row.image_count) for row in diagnostics.filter_counts] == [
        ("CLEAR", 2),
        ("BLUE", 1),
        (None, 1),
    ]
    assert [row.image_count for row in diagnostics.instrument_counts] == [2, 2]
    nulls = {row.column: row.null_count for row in diagnostics.null_counts}
    assert nulls["target_name"] == 1
    assert nulls["image_time"] == 1
    assert nulls["is_used"] == 4
    assert [
        (row.image_lines, row.image_line_samples, row.image_count)
        for row in diagnostics.shape_counts
    ] == [(800, 800, 1), (1000, 1000, 3)]
    assert diagnostics.unexpected_shapes == unexpected_shapes(connection)
    mismatch = diagnostics.unexpected_shapes[0]
    assert (
        mismatch.product_id,
        mismatch.image_lines,
        mismatch.image_line_samples,
        mismatch.label_lines,
        mismatch.label_line_samples,
    ) == ("C", 800, 800, 1000, 1000)
    assert [
        (row.day.isoformat(), row.image_count) for row in diagnostics.daily_counts
    ] == [
        ("1980-11-12", 1),
        ("1980-11-13", 2),
    ]

    random_ids = [row.product_id for row in diagnostics.random_thumbnails]
    repeated_ids = [
        row.product_id
        for row in random_thumbnails(connection, tmp_path, limit=4, seed=23)
    ]
    assert random_ids == repeated_ids
    assert set(random_ids) == {"A", "B", "C", "D"}
    assert next(
        row for row in diagnostics.random_thumbnails if row.product_id == "D"
    ).error

    closest = diagnostics.closest_approach_thumbnails
    assert [row.product_id for row in closest] == ["B", "D", "A"]
    assert closest[0].image is not None
    assert closest[1].image is None
    assert closest[1].error is not None


def test_closest_approach_ties_are_broken_by_time_then_product_id(
    tmp_path: Path,
) -> None:
    connection = _populated_connection()

    selected = closest_approach_thumbnails(
        connection,
        tmp_path,
        limit=3,
        closest_approach=CLOSEST_APPROACH,
    )

    assert [thumbnail.product_id for thumbnail in selected] == ["B", "D", "A"]


def test_helpers_validate_dynamic_inputs(tmp_path: Path) -> None:
    connection = _populated_connection()

    with pytest.raises(ValueError, match="unsupported category column"):
        category_counts(connection, "product_id")
    with pytest.raises(ValueError, match="limit must be non-negative"):
        random_thumbnails(connection, tmp_path, limit=-1)
    with pytest.raises(ValueError, match="sample_size must be non-negative"):
        load_ingest_diagnostics(connection, images_dir=tmp_path, sample_size=-1)
    with pytest.raises(ValueError, match="timezone-aware"):
        closest_approach_thumbnails(
            connection,
            tmp_path,
            closest_approach=datetime(1980, 11, 12),
        )


def _populated_connection():
    connection = connect(":memory:")
    connection.execute(IMAGE_METADATA_SCHEMA)
    rows = (
        (
            "A",
            "SATURN",
            "CLEAR",
            config.INSTRUMENT_NA,
            CLOSEST_APPROACH - timedelta(hours=2),
            '{"LINES": 1000, "LINE_SAMPLES": 1000}',
            1000,
            1000,
        ),
        (
            "B",
            "SATURN",
            "BLUE",
            config.INSTRUMENT_WA,
            CLOSEST_APPROACH + timedelta(hours=1),
            '{"LINES": 1000, "LINE_SAMPLES": 1000}',
            1000,
            1000,
        ),
        (
            "C",
            "IAPETUS",
            "CLEAR",
            config.INSTRUMENT_NA,
            None,
            '{"LINES": 1000, "LINE_SAMPLES": 1000}',
            800,
            800,
        ),
        (
            "D",
            None,
            None,
            config.INSTRUMENT_WA,
            CLOSEST_APPROACH + timedelta(hours=1),
            "{}",
            1000,
            1000,
        ),
    )
    connection.executemany(
        """
        INSERT INTO image_metadata (
          product_id, target_name, filter_name, instrument_name,
          image_time, pvl_json, image_lines, image_line_samples
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    return connection


def _write_image(images_dir: Path, product_id: str, value: float) -> None:
    image = np.full((2, 2), value, dtype=np.float32)
    with (images_dir / f"{product_id}.pkl").open("wb") as stream:
        pickle.dump(image, stream, protocol=5)
