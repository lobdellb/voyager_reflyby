from __future__ import annotations

import pickle
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from analysis import notebook_cog, notebook_normalize
from analysis.image_metrics_data import (
    NormalizationSample,
    deterministic_random_sample,
    draw_cog_overlay,
    load_cog_diagnostics,
    load_normalization_diagnostics,
    load_normalization_pair,
    open_readonly_database,
    rescale_image,
    select_time_samples,
)
from voyager_flyby import db

START = datetime(1980, 11, 1, tzinfo=UTC)


def _setup_metric_tables(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE image_metadata (
            product_id TEXT PRIMARY KEY,
            image_time TIMESTAMP
        );
        CREATE TABLE histogram_norm (
            product_id TEXT PRIMARY KEY,
            p01 REAL NOT NULL,
            p99 REAL NOT NULL
        );
        CREATE TABLE image_cog (
            product_id TEXT PRIMARY KEY,
            cog_row REAL,
            cog_col REAL,
            cog_spread_px REAL,
            cog_edge_dist_px REAL
        );
        """
    )


@pytest.fixture
def metric_connection(tmp_path: Path) -> sqlite3.Connection:
    connection = db.connect(tmp_path / "image-metrics.sqlite")
    _setup_metric_tables(connection)
    metadata_rows = tuple(
        (f"P{index}_GEOMED", START + timedelta(days=index)) for index in range(5)
    ) + (("UNTIMED_GEOMED", None), ("NULL_COG_GEOMED", START + timedelta(days=6)))
    connection.executemany("INSERT INTO image_metadata VALUES (?, ?)", metadata_rows)
    connection.executemany(
        "INSERT INTO histogram_norm VALUES (?, ?, ?)",
        (
            ("P0_GEOMED", 1.0, 11.0),
            ("P1_GEOMED", 2.0, 22.0),
            ("P2_GEOMED", 3.0, 3.0),
            ("UNTIMED_GEOMED", 4.0, 44.0),
        ),
    )
    connection.executemany(
        "INSERT INTO image_cog VALUES (?, ?, ?, ?, ?)",
        tuple(
            (
                f"P{index}_GEOMED",
                100.0 + index,
                200.0 + index,
                10.0 + index,
                90.0 - index,
            )
            for index in range(5)
        )
        + (
            ("UNTIMED_GEOMED", 400.0, 500.0, 25.0, 100.0),
            ("NULL_COG_GEOMED", None, None, None, None),
        ),
    )
    connection.commit()
    return connection


def test_notebooks_are_importable_marimo_apps_and_compile() -> None:
    for module in (notebook_normalize, notebook_cog):
        assert module.app is not None
        path = Path(module.__file__)
        compile(path.read_text(encoding="utf-8"), str(path), "exec")


def test_normalization_views_preserve_thresholds_ranges_and_utc_types(
    metric_connection: sqlite3.Connection,
) -> None:
    before = metric_connection.total_changes

    result = load_normalization_diagnostics(metric_connection, sample_size=3, seed=73)

    assert result.available
    assert result.metadata_available and result.thresholds_available
    assert len(result.threshold_rows) == 4
    rows = {row["product_id"]: row for row in result.threshold_rows}
    assert rows["P0_GEOMED"]["threshold_range"] == 10.0
    assert rows["P1_GEOMED"]["threshold_range"] == 20.0
    assert rows["P2_GEOMED"]["threshold_range"] == 0.0
    assert rows["UNTIMED_GEOMED"]["image_time"] is None
    assert rows["P0_GEOMED"]["image_time"] == START
    assert rows["P0_GEOMED"]["image_time"].tzinfo is UTC
    assert len(result.samples) == 3
    assert metric_connection.total_changes == before


def test_rescale_helper_clips_and_handles_degenerate_ranges() -> None:
    image = np.array([[-1.0, 0.0, 5.0, 10.0, 11.0, np.nan]], dtype=np.float32)

    result = rescale_image(image, 0.0, 10.0)

    assert result.dtype == np.uint8
    assert result.tolist() == [[0, 0, 127, 255, 255, 0]]
    assert np.array_equal(rescale_image(image, 3.0, 3.0), np.zeros_like(result))
    assert np.array_equal(rescale_image(image, 4.0, 3.0), np.zeros_like(result))
    with pytest.raises(ValueError, match="2-D"):
        rescale_image(np.zeros((2, 2, 2)), 0.0, 1.0)


def test_normalization_selection_is_seeded_deterministic_and_bounded() -> None:
    rows = tuple(
        NormalizationSample(f"P{index}", START + timedelta(days=index), 0.0, 1.0)
        for index in range(10)
    )

    first = deterministic_random_sample(rows, 4, seed=37)
    second = deterministic_random_sample(tuple(reversed(rows)), 4, seed=37)

    assert first == second
    assert len(first) == 4
    assert deterministic_random_sample(rows, 0, seed=37) == ()
    assert deterministic_random_sample(rows[:2], 5, seed=37) == rows[:2]


def test_cog_views_filter_nulls_and_time_sample_across_endpoints(
    metric_connection: sqlite3.Connection,
) -> None:
    before = metric_connection.total_changes

    result = load_cog_diagnostics(metric_connection, sample_size=3)

    assert result.available
    assert result.metadata_available and result.cog_available
    assert result.null_diagnostic_count == 1
    assert len(result.cog_rows) == 6
    assert len(result.timeline_rows) == 5
    assert tuple(sample.product_id for sample in result.samples) == (
        "P0_GEOMED",
        "P2_GEOMED",
        "P4_GEOMED",
    )
    assert all(row["cog_row"] is not None for row in result.cog_rows)
    assert all(row["image_time"].tzinfo is UTC for row in result.timeline_rows)
    assert metric_connection.total_changes == before


def test_time_selection_is_deterministic_for_ties_and_single_sample() -> None:
    rows = tuple(
        {"product_id": product_id, "image_time": START + timedelta(days=day)}
        for product_id, day in (
            ("D", 3),
            ("B", 1),
            ("A", 1),
            ("C", 2),
            ("E", 4),
        )
    )

    selected = select_time_samples(rows, 3)

    assert tuple(row["product_id"] for row in selected) == ("A", "C", "E")
    assert select_time_samples(rows, 1)[0]["product_id"] == "C"
    assert select_time_samples(rows, 0) == ()


def test_overlay_uses_column_as_x_and_row_as_y_without_mutating_source() -> None:
    source = Image.new("L", (12, 10), color=0)

    result = draw_cog_overlay(source, cog_row=3.0, cog_col=7.0, radius=0)

    assert result.getpixel((7, 3)) == (255, 0, 0)
    assert result.getpixel((3, 7)) == (0, 0, 0)
    assert source.mode == "L" and source.getpixel((7, 3)) == 0
    with pytest.raises(ValueError, match="finite"):
        draw_cog_overlay(source, cog_row=float("nan"), cog_col=2.0)


def test_images_are_rescaled_only_on_demand_without_creating_a_cache(
    tmp_path: Path,
) -> None:
    source_path = tmp_path / "SAMPLE.pkl"
    with source_path.open("wb") as stream:
        pickle.dump(np.arange(100, dtype=np.float32).reshape(10, 10), stream)
    sample = NormalizationSample("SAMPLE", START, 10.0, 90.0)

    raw, rescaled, error = load_normalization_pair(sample, images_dir=tmp_path)

    assert error is None
    assert raw is not None and rescaled is not None
    assert raw.size == (10, 10) and rescaled.size == (10, 10)
    assert tuple(path.name for path in tmp_path.iterdir()) == ("SAMPLE.pkl",)

    missing_raw, missing_rescaled, missing_error = load_normalization_pair(
        NormalizationSample("MISSING", START, 0.0, 1.0), images_dir=tmp_path
    )
    assert missing_raw is None and missing_rescaled is None
    assert missing_error is not None and "Missing cached image" in missing_error


def test_missing_empty_and_readonly_database_states_are_safe(tmp_path: Path) -> None:
    connection = db.connect(tmp_path / "empty.sqlite")
    missing_normalize = load_normalization_diagnostics(connection)
    missing_cog = load_cog_diagnostics(connection)
    assert not missing_normalize.available
    assert "histogram_norm is missing" in missing_normalize.message
    assert not missing_cog.available
    assert "image_cog is missing" in missing_cog.message

    _setup_metric_tables(connection)
    connection.commit()
    empty_normalize = load_normalization_diagnostics(connection)
    empty_cog = load_cog_diagnostics(connection)
    assert not empty_normalize.available and empty_normalize.thresholds_available
    assert "contains no thresholds" in empty_normalize.message
    assert not empty_cog.available and empty_cog.cog_available
    assert "contains no diagnostic rows" in empty_cog.message
    connection.close()

    absent_path = tmp_path / "absent.sqlite"
    absent, absent_message = open_readonly_database(absent_path)
    assert absent is None and "not found" in absent_message
    assert not absent_path.exists()

    readonly, readonly_message = open_readonly_database(tmp_path / "empty.sqlite")
    assert readonly_message == "" and readonly is not None
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        readonly.execute("DELETE FROM histogram_norm")
    readonly.close()
