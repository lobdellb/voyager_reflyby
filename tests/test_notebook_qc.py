"""Tests for QC notebook imports and testable diagnostic helpers."""

from __future__ import annotations

import ast
import importlib
import pickle
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import marimo
import numpy as np
import pytest

from voyager_flyby import config
from voyager_flyby.diagnostics.qc import (
    exclusion_report,
    sample_excluded_thumbnails,
    usage_timeline,
)
from voyager_flyby.stages.ingest import IngestStage


def insert_qc_row(
    connection: sqlite3.Connection,
    product_id: str,
    *,
    image_time: datetime | None,
    hand_bad: int | None,
    saturn: int | None,
    timed: int | None,
    expected_shape: int | None,
    used: int | None,
) -> None:
    connection.execute(
        """
        INSERT INTO image_metadata (
          product_id, instrument_name, image_time, pvl_json,
          is_hand_flagged_bad, is_saturn_target, has_image_time,
          is_expected_shape, is_used
        ) VALUES (?, ?, ?, '{}', ?, ?, ?, ?, ?)
        """,
        (
            product_id,
            config.INSTRUMENT_NA,
            image_time,
            hand_bad,
            saturn,
            timed,
            expected_shape,
            used,
        ),
    )


def populate_qc_rows(connection: sqlite3.Connection) -> None:
    day_one = datetime(1980, 11, 1, 12, tzinfo=UTC)
    day_two = datetime(1980, 11, 2, 12, tzinfo=UTC)
    insert_qc_row(
        connection,
        "A_USED",
        image_time=day_one,
        hand_bad=0,
        saturn=1,
        timed=1,
        expected_shape=1,
        used=1,
    )
    insert_qc_row(
        connection,
        "B_HAND",
        image_time=day_one,
        hand_bad=1,
        saturn=1,
        timed=1,
        expected_shape=1,
        used=0,
    )
    insert_qc_row(
        connection,
        "C_OFF_UNTIMED",
        image_time=None,
        hand_bad=0,
        saturn=0,
        timed=0,
        expected_shape=1,
        used=0,
    )
    insert_qc_row(
        connection,
        "D_SHAPE",
        image_time=day_two,
        hand_bad=0,
        saturn=1,
        timed=1,
        expected_shape=0,
        used=0,
    )
    insert_qc_row(
        connection,
        "E_HAND_OFF",
        image_time=day_two,
        hand_bad=1,
        saturn=0,
        timed=1,
        expected_shape=1,
        used=0,
    )
    insert_qc_row(
        connection,
        "P_PENDING",
        image_time=day_two,
        hand_bad=None,
        saturn=None,
        timed=None,
        expected_shape=None,
        used=None,
    )
    connection.commit()


def write_image(images_dir: Path, product_id: str, value: float) -> None:
    images_dir.mkdir(parents=True, exist_ok=True)
    with (images_dir / f"{product_id}.pkl").open("wb") as stream:
        pickle.dump(np.full((3, 3), value, dtype=np.float32), stream, protocol=5)


def test_notebook_imports_as_marimo_application() -> None:
    module = importlib.import_module("analysis.notebook_qc")

    assert isinstance(module.app, marimo.App)


def test_notebook_closes_default_connection_after_loading_reports() -> None:
    notebook_path = Path(__file__).parents[1] / "src/analysis/notebook_qc.py"
    tree = ast.parse(notebook_path.read_text(encoding="utf-8"))

    managed_connection = next(
        (
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.With)
            and len(node.items) == 1
            and isinstance(node.items[0].context_expr, ast.Call)
            and isinstance(node.items[0].context_expr.func, ast.Name)
            and node.items[0].context_expr.func.id == "closing"
            and len(node.items[0].context_expr.args) == 1
            and isinstance(node.items[0].context_expr.args[0], ast.Call)
            and isinstance(node.items[0].context_expr.args[0].func, ast.Name)
            and node.items[0].context_expr.args[0].func.id == "connect"
            and isinstance(node.items[0].optional_vars, ast.Name)
            and node.items[0].optional_vars.id == "connection"
        ),
        None,
    )

    assert managed_connection is not None
    calls_inside_scope = {
        call.func.id
        for call in ast.walk(managed_connection)
        if isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
    }
    assert {
        "exclusion_report",
        "usage_timeline",
        "sample_excluded_thumbnails",
    } <= calls_inside_scope


def test_exclusion_counts_include_individual_and_overlapping_reasons(
    db_connection: sqlite3.Connection,
) -> None:
    IngestStage().setup(db_connection)
    populate_qc_rows(db_connection)

    report = exclusion_report(db_connection)

    assert {count.reason: count.count for count in report.counts} == {
        "hand_flagged_bad": 2,
        "not_saturn": 2,
        "missing_image_time": 1,
        "unexpected_shape": 1,
    }
    assert report.evaluated_count == 5
    assert report.pending_count == 1
    assert report.overlapping_count == 2
    assert report.message == "1 image row(s) do not yet have complete QC reason flags."


def test_usage_timeline_stacks_used_and_unused_by_utc_day(
    db_connection: sqlite3.Connection,
) -> None:
    IngestStage().setup(db_connection)
    populate_qc_rows(db_connection)

    report = usage_timeline(db_connection)

    assert [(str(row.day), row.used, row.unused) for row in report.rows] == [
        ("1980-11-01", 1, 1),
        ("1980-11-02", 0, 2),
    ]
    assert report.null_time_count == 1
    assert report.pending_count == 1
    assert "1 image row(s) have no image time" in report.message
    assert "1 dated image row(s) do not yet have a QC decision" in report.message


def test_excluded_thumbnail_sample_is_deterministic_labelled_and_load_safe(
    db_connection: sqlite3.Connection,
    tmp_path: Path,
) -> None:
    IngestStage().setup(db_connection)
    populate_qc_rows(db_connection)
    images_dir = tmp_path / "images"
    for index, product_id in enumerate(("B_HAND", "D_SHAPE", "E_HAND_OFF")):
        write_image(images_dir, product_id, float(index))

    first = sample_excluded_thumbnails(
        db_connection, images_dir=images_dir, limit=3, seed=7
    )
    second = sample_excluded_thumbnails(
        db_connection, images_dir=images_dir, limit=3, seed=7
    )
    complete = sample_excluded_thumbnails(
        db_connection, images_dir=images_dir, limit=16, seed=7
    )

    assert [row.product_id for row in first.rows] == [
        row.product_id for row in second.rows
    ]
    assert len(first.rows) == 3
    reasons = {row.product_id: row.reasons for row in complete.rows}
    assert reasons == {
        "B_HAND": ("hand flagged",),
        "C_OFF_UNTIMED": ("not Saturn", "missing image time"),
        "D_SHAPE": ("unexpected shape",),
        "E_HAND_OFF": ("hand flagged", "not Saturn"),
    }
    missing = next(row for row in complete.rows if row.product_id == "C_OFF_UNTIMED")
    assert missing.image is None
    assert missing.load_error is not None
    assert "could not be loaded" in complete.message
    for row in complete.rows:
        if row.product_id != "C_OFF_UNTIMED":
            assert row.image is not None
            assert row.image.dtype == np.float32


def test_empty_and_partially_populated_databases_return_explanations(
    db_connection: sqlite3.Connection,
) -> None:
    assert "image_metadata is missing" in exclusion_report(db_connection).message
    assert "image_metadata is missing" in usage_timeline(db_connection).message
    assert (
        "image_metadata is missing" in sample_excluded_thumbnails(db_connection).message
    )

    db_connection.execute(
        "CREATE TABLE image_metadata (product_id TEXT PRIMARY KEY, is_used INTEGER)"
    )

    assert "lacks" in exclusion_report(db_connection).message
    assert "lacks" in usage_timeline(db_connection).message
    assert "lacks" in sample_excluded_thumbnails(db_connection).message


def test_empty_complete_schema_has_explanatory_results(
    db_connection: sqlite3.Connection,
) -> None:
    IngestStage().setup(db_connection)

    exclusions = exclusion_report(db_connection)
    timeline = usage_timeline(db_connection)
    thumbnails = sample_excluded_thumbnails(db_connection)

    assert exclusions.evaluated_count == 0
    assert "No image metadata rows" in exclusions.message
    assert timeline.rows == ()
    assert "No image metadata rows" in timeline.message
    assert thumbnails.rows == ()
    assert thumbnails.message == "No excluded QC images are available."


def test_thumbnail_limit_validation(db_connection: sqlite3.Connection) -> None:
    with pytest.raises(ValueError, match="non-negative"):
        sample_excluded_thumbnails(db_connection, limit=-1)
