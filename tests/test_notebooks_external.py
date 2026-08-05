from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from analysis import notebook_horizons, notebook_opus
from analysis.external_geometry_data import (
    load_horizons_diagnostics,
    load_opus_diagnostics,
    open_readonly_database,
    vector_magnitude,
)
from voyager_flyby import db
from voyager_flyby.stages import horizons, opus

FIXTURES = Path(__file__).parent / "fixtures"
OPUS_FIXTURE = FIXTURES / "opus" / "c3250013.json"
HORIZONS_FIXTURE = FIXTURES / "horizons" / "voyager1_saturn_vectors.txt"
PRODUCT_ID = "C3250013_GEOMED"
START = datetime(1980, 11, 12, tzinfo=UTC)


@pytest.fixture
def representative_connection(tmp_path: Path) -> sqlite3.Connection:
    connection = db.connect(tmp_path / "external-notebooks.sqlite")
    connection.execute(
        """
        CREATE TABLE image_metadata (
            product_id TEXT PRIMARY KEY,
            image_time TIMESTAMP
        )
        """
    )
    connection.executemany(
        "INSERT INTO image_metadata VALUES (?, ?)",
        (
            (PRODUCT_ID, START + timedelta(minutes=5)),
            ("BOUNDARY_GEOMED", START),
            ("BEFORE_GEOMED", START - timedelta(seconds=1)),
            ("AFTER_GEOMED", START + timedelta(minutes=21)),
            ("UNTIMED_GEOMED", None),
        ),
    )

    opus.setup_schema(connection)
    parsed_opus = opus.parse_response(OPUS_FIXTURE.read_bytes(), PRODUCT_ID)
    connection.executemany(
        """
        INSERT INTO opus_geometry (
            product_id, phase_angle_deg, sub_spacecraft_latitude_deg,
            sub_spacecraft_longitude_deg, ring_intercept_distance_km, opus_json
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            (
                parsed_opus.product_id,
                parsed_opus.phase_angle_deg,
                parsed_opus.sub_spacecraft_latitude_deg,
                parsed_opus.sub_spacecraft_longitude_deg,
                parsed_opus.ring_intercept_distance_km,
                parsed_opus.opus_json,
            ),
            ("BOUNDARY_GEOMED", None, -2.5, 42.0, None, "{}"),
            ("ORPHAN_GEOMED", 80.0, 1.0, 2.0, 3.0, "{}"),
        ),
    )

    horizons.setup_schema(connection)
    vectors = horizons.parse_response(HORIZONS_FIXTURE.read_bytes())
    connection.executemany(
        """
        INSERT INTO horizons_state (
            time, x_km, y_km, z_km, vx_km_s, vy_km_s, vz_km_s
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            (
                vector.time,
                vector.x_km,
                vector.y_km,
                vector.z_km,
                vector.vx_km_s,
                vector.vy_km_s,
                vector.vz_km_s,
            )
            for vector in vectors
        ),
    )
    connection.commit()
    return connection


def test_notebooks_are_importable_marimo_apps_and_compile() -> None:
    for module in (notebook_opus, notebook_horizons):
        assert module.app is not None
        path = Path(module.__file__)
        compile(path.read_text(encoding="utf-8"), str(path), "exec")


def test_opus_views_include_example_distributions_and_exact_match_counts(
    representative_connection: sqlite3.Connection,
) -> None:
    before = representative_connection.total_changes

    result = load_opus_diagnostics(representative_connection)

    assert result.available
    assert result.metadata_available and result.geometry_available
    assert result.metadata_count == 5
    assert result.geometry_count == 3
    assert result.example_row == {
        "product_id": "BOUNDARY_GEOMED",
        "phase_angle_deg": None,
        "sub_spacecraft_latitude_deg": -2.5,
        "sub_spacecraft_longitude_deg": 42.0,
        "ring_intercept_distance_km": None,
        "opus_json": "{}",
    }
    assert result.geometry_rows[1]["product_id"] == PRODUCT_ID
    assert result.geometry_rows[1]["phase_angle_deg"] == pytest.approx(14.812)
    assert result.geometry_rows[1]["ring_intercept_distance_km"] == pytest.approx(
        107_700_000.0
    )
    assert result.coverage_counts == (
        {"match_status": "With OPUS match", "image_count": 2},
        {"match_status": "Without OPUS match", "image_count": 3},
    )
    assert representative_connection.total_changes == before


def test_horizons_views_compute_magnitudes_and_classify_inclusive_coverage(
    representative_connection: sqlite3.Connection,
) -> None:
    before = representative_connection.total_changes

    result = load_horizons_diagnostics(representative_connection)

    assert result.available
    assert result.metadata_available and result.state_available
    assert len(result.state_rows) == 3
    first = result.state_rows[0]
    assert first["time"] == START
    assert first["time"].tzinfo is UTC
    assert first["distance_km"] == pytest.approx(
        vector_magnitude(first["x_km"], first["y_km"], first["z_km"])
    )
    assert first["distance_km"] == pytest.approx(1_539_664.0168911389)
    assert first["speed_km_s"] == pytest.approx(16.71409144481774)
    assert result.coverage_start == START
    assert result.coverage_end == START + timedelta(minutes=20)
    assert result.null_image_time_count == 1

    classifications = {
        row["product_id"]: row["coverage_status"] for row in result.image_time_rows
    }
    assert classifications == {
        "AFTER_GEOMED": "Outside Horizons range",
        "BEFORE_GEOMED": "Outside Horizons range",
        "BOUNDARY_GEOMED": "Inside Horizons range",
        PRODUCT_ID: "Inside Horizons range",
    }
    assert all(
        isinstance(row["image_time"], datetime) and row["image_time"].tzinfo is UTC
        for row in result.image_time_rows
    )
    assert representative_connection.total_changes == before


def test_vector_magnitude_uses_all_three_components() -> None:
    assert vector_magnitude(3, 4, 12) == 13
    assert vector_magnitude(1, 2, 2) == 3


def test_missing_empty_and_partial_tables_have_clear_states(tmp_path: Path) -> None:
    connection = db.connect(tmp_path / "states.sqlite")

    missing_opus = load_opus_diagnostics(connection)
    missing_horizons = load_horizons_diagnostics(connection)
    assert not missing_opus.available
    assert "image_metadata is missing" in missing_opus.message
    assert "opus_geometry is missing" in missing_opus.message
    assert not missing_horizons.available
    assert "horizons_state is missing" in missing_horizons.message

    connection.execute(
        """
        CREATE TABLE image_metadata (
            product_id TEXT PRIMARY KEY,
            image_time TIMESTAMP
        )
        """
    )
    connection.execute("INSERT INTO image_metadata VALUES ('ONLY_IMAGE', ?)", (START,))
    connection.commit()

    partial_opus = load_opus_diagnostics(connection)
    partial_horizons = load_horizons_diagnostics(connection)
    assert partial_opus.available and not partial_opus.geometry_available
    assert partial_opus.coverage_counts == (
        {"match_status": "With OPUS match", "image_count": 0},
        {"match_status": "Without OPUS match", "image_count": 1},
    )
    assert not partial_horizons.available
    assert partial_horizons.image_time_rows == (
        {
            "product_id": "ONLY_IMAGE",
            "image_time": START,
            "coverage_status": "No Horizons coverage",
        },
    )

    opus.setup_schema(connection)
    horizons.setup_schema(connection)
    empty_opus = load_opus_diagnostics(connection)
    empty_horizons = load_horizons_diagnostics(connection)
    assert empty_opus.geometry_available and empty_opus.geometry_count == 0
    assert "contains no rows" in empty_opus.message
    assert empty_horizons.state_available and not empty_horizons.available
    assert "contains no vectors" in empty_horizons.message


def test_readonly_open_preserves_utc_types_and_rejects_writes(
    representative_connection: sqlite3.Connection,
) -> None:
    database_path = Path(
        representative_connection.execute("PRAGMA database_list").fetchone()["file"]
    )
    readonly, message = open_readonly_database(database_path)

    assert message == ""
    assert readonly is not None
    result = load_horizons_diagnostics(readonly)
    assert result.state_rows[0]["time"].tzinfo is UTC
    assert result.image_time_rows[0]["image_time"].tzinfo is UTC
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        readonly.execute("DELETE FROM horizons_state")
    readonly.close()

    absent = database_path.with_name("absent.sqlite")
    missing, missing_message = open_readonly_database(absent)
    assert missing is None
    assert "not found" in missing_message
    assert not absent.exists()
