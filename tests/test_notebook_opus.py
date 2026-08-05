"""Tests for OPUS notebook imports and testable diagnostic helpers."""

from __future__ import annotations

import ast
import importlib
import sqlite3
from pathlib import Path

import marimo

from voyager_flyby import config
from voyager_flyby.diagnostics.opus import (
    example_geometry,
    geometry_distributions,
    join_coverage,
)
from voyager_flyby.stages.ingest import IngestStage
from voyager_flyby.stages.opus import OpusStage


def insert_metadata(connection: sqlite3.Connection, product_id: str) -> None:
    connection.execute(
        """
        INSERT INTO image_metadata (product_id, instrument_name, pvl_json)
        VALUES (?, ?, '{}')
        """,
        (product_id, config.INSTRUMENT_NA),
    )


def insert_geometry(
    connection: sqlite3.Connection,
    product_id: str,
    *,
    phase: float | None,
    latitude: float | None,
    longitude: float | None,
    ring_distance: float | None,
) -> None:
    connection.execute(
        """
        INSERT INTO opus_geometry (
          product_id, phase_angle_deg, sub_spacecraft_latitude_deg,
          sub_spacecraft_longitude_deg, ring_intercept_distance_km, opus_json
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            product_id,
            phase,
            latitude,
            longitude,
            ring_distance,
            f'{{"product": "{product_id}"}}',
        ),
    )


def populate_tables(connection: sqlite3.Connection) -> None:
    IngestStage().setup(connection)
    OpusStage().setup(connection)
    for product_id in ("D_NULL", "C_MISSING", "B_SECOND", "A_FIRST"):
        insert_metadata(connection, product_id)
    insert_geometry(
        connection,
        "B_SECOND",
        phase=20.0,
        latitude=None,
        longitude=40.0,
        ring_distance=200.0,
    )
    insert_geometry(
        connection,
        "A_FIRST",
        phase=10.0,
        latitude=-5.0,
        longitude=30.0,
        ring_distance=100.0,
    )
    insert_geometry(
        connection,
        "D_NULL",
        phase=None,
        latitude=None,
        longitude=None,
        ring_distance=None,
    )
    connection.commit()


def test_notebook_imports_as_marimo_application() -> None:
    module = importlib.import_module("analysis.notebook_opus")

    assert isinstance(module.app, marimo.App)


def test_notebook_closes_default_connection_after_loading_reports() -> None:
    notebook_path = Path(__file__).parents[1] / "src/analysis/notebook_opus.py"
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
        "example_geometry",
        "geometry_distributions",
        "join_coverage",
    } <= calls_inside_scope


def test_example_row_is_complete_and_deterministic(
    db_connection: sqlite3.Connection,
) -> None:
    populate_tables(db_connection)

    report = example_geometry(db_connection)

    assert report.message is None
    assert report.row is not None
    assert report.row.product_id == "A_FIRST"
    assert report.row.phase_angle_deg == 10.0
    assert report.row.sub_spacecraft_latitude_deg == -5.0
    assert report.row.sub_spacecraft_longitude_deg == 30.0
    assert report.row.ring_intercept_distance_km == 100.0
    assert report.row.opus_json == '{"product": "A_FIRST"}'


def test_three_distributions_omit_nulls_and_preserve_product_order(
    db_connection: sqlite3.Connection,
) -> None:
    populate_tables(db_connection)

    report = geometry_distributions(db_connection)
    by_field = {series.field: series for series in report.series}

    assert set(by_field) == {
        "phase_angle_deg",
        "sub_spacecraft_latitude_deg",
        "ring_intercept_distance_km",
    }
    assert by_field["phase_angle_deg"].values == (10.0, 20.0)
    assert by_field["phase_angle_deg"].null_count == 1
    assert by_field["sub_spacecraft_latitude_deg"].values == (-5.0,)
    assert by_field["sub_spacecraft_latitude_deg"].null_count == 2
    assert by_field["ring_intercept_distance_km"].values == (100.0, 200.0)
    assert by_field["ring_intercept_distance_km"].null_count == 1
    assert report.row_count == 3
    assert report.message == "4 NULL geometry value(s) are omitted from plots."


def test_metadata_join_coverage_counts_matches_and_gaps(
    db_connection: sqlite3.Connection,
) -> None:
    populate_tables(db_connection)

    report = join_coverage(db_connection)

    assert report.with_geometry == 3
    assert report.without_geometry == 1
    assert report.total == 4
    assert report.message is None


def test_coverage_remains_explanatory_when_geometry_table_is_missing(
    db_connection: sqlite3.Connection,
) -> None:
    IngestStage().setup(db_connection)
    insert_metadata(db_connection, "A")
    insert_metadata(db_connection, "B")
    db_connection.commit()

    report = join_coverage(db_connection)

    assert report.with_geometry == 0
    assert report.without_geometry == 2
    assert report.total == 2
    assert "opus_geometry is missing" in report.message
    assert "No metadata rows can be matched" in report.message


def test_missing_and_partial_schemas_return_explanations(
    db_connection: sqlite3.Connection,
) -> None:
    assert "opus_geometry is missing" in example_geometry(db_connection).message
    assert "opus_geometry is missing" in geometry_distributions(db_connection).message
    assert "image_metadata is missing" in join_coverage(db_connection).message

    db_connection.execute("CREATE TABLE opus_geometry (product_id TEXT PRIMARY KEY)")
    db_connection.execute("CREATE TABLE image_metadata (image_time TIMESTAMP)")

    assert "lacks" in example_geometry(db_connection).message
    assert "lacks" in geometry_distributions(db_connection).message
    assert "lacks" in join_coverage(db_connection).message


def test_empty_complete_tables_have_explanatory_results(
    db_connection: sqlite3.Connection,
) -> None:
    IngestStage().setup(db_connection)
    OpusStage().setup(db_connection)

    example = example_geometry(db_connection)
    distributions = geometry_distributions(db_connection)
    coverage = join_coverage(db_connection)

    assert example.row is None
    assert example.message == "No OPUS geometry rows are available."
    assert distributions.row_count == 0
    assert "No OPUS geometry rows" in distributions.message
    assert coverage.total == 0
    assert "No image metadata rows" in coverage.message
