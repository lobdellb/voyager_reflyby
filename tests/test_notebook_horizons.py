"""Tests for Horizons notebook imports and testable diagnostic helpers."""

from __future__ import annotations

import importlib
import sqlite3
from datetime import UTC, datetime, timedelta

import marimo

from voyager_flyby import config
from voyager_flyby.diagnostics.horizons import (
    coverage_overlay,
    load_horizons_diagnostics,
    trajectory_report,
)
from voyager_flyby.stages.horizons import HorizonsStage
from voyager_flyby.stages.ingest import IngestStage


def test_notebook_imports_as_marimo_application() -> None:
    module = importlib.import_module("analysis.notebook_horizons")

    assert isinstance(module.app, marimo.App)


def test_missing_and_partial_schemas_return_explanations(
    db_connection: sqlite3.Connection,
) -> None:
    assert "horizons_state is missing" in trajectory_report(db_connection).message
    assert "horizons_state is missing" in coverage_overlay(db_connection).message

    db_connection.execute("CREATE TABLE horizons_state (time TIMESTAMP)")
    db_connection.execute(
        "INSERT INTO horizons_state VALUES (?)",
        (datetime(1980, 11, 1, tzinfo=UTC),),
    )

    assert "horizons_state lacks" in trajectory_report(db_connection).message
    assert "image_metadata is missing" in coverage_overlay(db_connection).message

    db_connection.execute("CREATE TABLE image_metadata (product_id TEXT PRIMARY KEY)")

    assert "image_metadata lacks" in coverage_overlay(db_connection).message


def test_empty_complete_tables_have_explanatory_results(
    db_connection: sqlite3.Connection,
) -> None:
    HorizonsStage().setup(db_connection)
    IngestStage().setup(db_connection)

    diagnostics = load_horizons_diagnostics(db_connection)

    assert diagnostics.trajectory.points == ()
    assert diagnostics.trajectory.message == "No Horizons state vectors are available."
    assert diagnostics.coverage.coverage_start is None
    assert diagnostics.coverage.markers == ()
    assert "No Horizons state vectors" in diagnostics.coverage.message


def test_trajectory_is_time_ordered_with_distance_and_speed_magnitudes(
    db_connection: sqlite3.Connection,
) -> None:
    HorizonsStage().setup(db_connection)
    first = datetime(1980, 11, 1, tzinfo=UTC)
    second = first + timedelta(minutes=10)
    third = first + timedelta(minutes=20)
    db_connection.executemany(
        "INSERT INTO horizons_state VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            (third, -8.0, 15.0, 0.0, 1.0, 2.0, 2.0),
            (first, 3.0, 4.0, 0.0, 0.0, 0.0, 2.0),
            (second, 0.0, 0.0, 12.0, 3.0, 4.0, 0.0),
        ),
    )

    report = trajectory_report(db_connection)

    assert report.message is None
    assert [point.time for point in report.points] == [first, second, third]
    assert [point.distance_km for point in report.points] == [5.0, 12.0, 17.0]
    assert [point.speed_km_s for point in report.points] == [2.0, 5.0, 3.0]
    assert (
        report.points[0].x_km,
        report.points[0].y_km,
        report.points[0].z_km,
    ) == (3.0, 4.0, 0.0)


def test_coverage_marks_inclusive_range_and_red_candidates_deterministically(
    db_connection: sqlite3.Connection,
) -> None:
    HorizonsStage().setup(db_connection)
    IngestStage().setup(db_connection)
    start = datetime(1980, 11, 1, tzinfo=UTC)
    middle = start + timedelta(minutes=10)
    end = start + timedelta(minutes=20)
    db_connection.executemany(
        "INSERT INTO horizons_state VALUES (?, 1, 2, 3, 4, 5, 6)",
        ((end,), (start,), (middle,)),
    )
    for product_id, image_time in (
        ("AFTER", end + timedelta(seconds=1)),
        ("Z_TIE", middle),
        ("NULL", None),
        ("END", end),
        ("BEFORE", start - timedelta(seconds=1)),
        ("A_TIE", middle),
        ("START", start),
    ):
        _insert_metadata(db_connection, product_id, image_time)

    report = coverage_overlay(db_connection)

    assert report.coverage_start == start
    assert report.coverage_end == end
    assert [marker.product_id for marker in report.markers] == [
        "BEFORE",
        "START",
        "A_TIE",
        "Z_TIE",
        "END",
        "AFTER",
    ]
    assert [marker.in_range for marker in report.markers] == [
        False,
        True,
        True,
        True,
        True,
        False,
    ]
    assert report.null_time_count == 1
    assert report.out_of_range_count == 2
    assert "1 image row(s) have NULL image_time" in report.message
    assert "2 dated image row(s) fall outside Horizons coverage" in report.message

    repeated = coverage_overlay(db_connection)
    assert repeated.markers == report.markers


def test_empty_metadata_is_explained_when_horizons_range_exists(
    db_connection: sqlite3.Connection,
) -> None:
    HorizonsStage().setup(db_connection)
    IngestStage().setup(db_connection)
    timestamp = datetime(1980, 11, 1, tzinfo=UTC)
    db_connection.execute(
        "INSERT INTO horizons_state VALUES (?, 1, 2, 3, 4, 5, 6)",
        (timestamp,),
    )

    report = coverage_overlay(db_connection)

    assert report.coverage_start == timestamp
    assert report.coverage_end == timestamp
    assert report.markers == ()
    assert report.message == "No image metadata rows are available for coverage."


def test_incomplete_vector_rows_are_omitted_with_an_explanation(
    db_connection: sqlite3.Connection,
) -> None:
    db_connection.execute(
        """
        CREATE TABLE horizons_state (
          time TIMESTAMP, x_km REAL, y_km REAL, z_km REAL,
          vx_km_s REAL, vy_km_s REAL, vz_km_s REAL
        )
        """
    )
    timestamp = datetime(1980, 11, 1, tzinfo=UTC)
    db_connection.execute(
        "INSERT INTO horizons_state VALUES (?, 3, 4, 0, 0, 0, 2)",
        (timestamp,),
    )
    db_connection.execute(
        "INSERT INTO horizons_state VALUES (?, NULL, 4, 0, 0, 0, 2)",
        (timestamp + timedelta(minutes=10),),
    )

    report = trajectory_report(db_connection)

    assert len(report.points) == 1
    assert report.message == "1 incomplete Horizons vector row(s) were omitted."


def _insert_metadata(
    connection: sqlite3.Connection,
    product_id: str,
    image_time: datetime | None,
) -> None:
    connection.execute(
        """
        INSERT INTO image_metadata (
          product_id, instrument_name, image_time, pvl_json
        ) VALUES (?, ?, ?, '{}')
        """,
        (product_id, config.INSTRUMENT_NA, image_time),
    )
