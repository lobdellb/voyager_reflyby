from __future__ import annotations

import pickle
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from analysis import notebook_ingest, notebook_qc
from analysis.ingest_qc_data import (
    SATURN_CLOSEST_APPROACH,
    exclusion_reasons,
    load_ingest_diagnostics,
    load_qc_diagnostics,
    load_thumbnail,
    open_readonly_database,
)
from voyager_flyby import config, db
from voyager_flyby.stages import ingest


def _insert_metadata(
    connection: sqlite3.Connection,
    product_id: str,
    *,
    target_name: str | None = "SATURN",
    filter_name: str | None = "CLEAR",
    instrument_name: str = config.INSTRUMENT_NA,
    image_time: datetime | None = SATURN_CLOSEST_APPROACH,
    shape: tuple[int, int] = (1000, 1000),
    label_shape: tuple[int, int] = (1000, 1000),
    hand_bad: int | None = 0,
    saturn: int | None = 1,
    has_time: int | None = 1,
    expected_shape: int | None = 1,
    used: int | None = 1,
) -> None:
    connection.execute(
        """
        INSERT INTO image_metadata (
            product_id, image_id, target_name, instrument_name, filter_name,
            image_time, exposure_duration, scan_mode_id, gain_mode_id,
            edit_mode_id, pvl_json, image_lines, image_line_samples,
            is_hand_flagged_bad, is_saturn_target, has_image_time,
            is_expected_shape, is_used
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, json_object(
            'IMAGE', json_object('LINES', ?, 'LINE_SAMPLES', ?)
        ), ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            product_id,
            product_id.removesuffix("_GEOMED"),
            target_name,
            instrument_name,
            filter_name,
            image_time,
            0.96,
            "3:1",
            "HIGH",
            "1:1",
            label_shape[0],
            label_shape[1],
            shape[0],
            shape[1],
            hand_bad,
            saturn,
            has_time,
            expected_shape,
            used,
        ),
    )


@pytest.fixture
def representative_connection(tmp_path: Path) -> sqlite3.Connection:
    connection = db.connect(tmp_path / "representative.sqlite")
    ingest.setup_schema(connection)
    approach = SATURN_CLOSEST_APPROACH
    _insert_metadata(connection, "A_GEOMED", image_time=approach + timedelta(minutes=5))
    _insert_metadata(
        connection,
        "B_GEOMED",
        filter_name=None,
        instrument_name=config.INSTRUMENT_WA,
        image_time=approach - timedelta(days=2),
        hand_bad=1,
        used=0,
    )
    _insert_metadata(
        connection,
        "C_GEOMED",
        target_name="IAPETUS",
        image_time=None,
        shape=(800, 800),
        label_shape=(1000, 1000),
        saturn=0,
        has_time=0,
        expected_shape=0,
        used=0,
    )
    _insert_metadata(
        connection,
        "D_GEOMED",
        target_name="DARK",
        image_time=approach + timedelta(days=1),
        hand_bad=1,
        saturn=0,
        used=0,
    )
    _insert_metadata(
        connection,
        "E_GEOMED",
        image_time=approach + timedelta(days=3),
        hand_bad=None,
        saturn=None,
        has_time=None,
        expected_shape=None,
        used=None,
    )
    _insert_metadata(
        connection,
        "F_GEOMED",
        image_time=None,
        has_time=0,
        used=0,
    )
    connection.commit()
    return connection


def test_notebooks_are_importable_marimo_apps_and_compile() -> None:
    for module in (notebook_ingest, notebook_qc):
        assert module.app is not None
        path = Path(module.__file__)
        compile(path.read_text(encoding="utf-8"), str(path), "exec")


def test_ingest_diagnostics_cover_all_specified_views(
    representative_connection: sqlite3.Connection,
) -> None:
    before = representative_connection.total_changes

    result = load_ingest_diagnostics(representative_connection, sample_size=3, seed=41)

    assert result.available
    assert result.total_images == 6
    assert result.target_counts == (
        {"target_name": "SATURN", "image_count": 4},
        {"target_name": "DARK", "image_count": 1},
        {"target_name": "IAPETUS", "image_count": 1},
    )
    assert result.filter_counts[0] == {"filter_name": "CLEAR", "image_count": 5}
    assert result.instrument_counts == (
        {
            "instrument_name": config.INSTRUMENT_NA,
            "image_count": 5,
        },
        {
            "instrument_name": config.INSTRUMENT_WA,
            "image_count": 1,
        },
    )
    null_counts = {row["column"]: row["null_count"] for row in result.null_counts}
    assert null_counts["filter_name"] == 1
    assert null_counts["image_time"] == 2
    assert null_counts["is_used"] == 1
    assert result.dimension_counts == (
        {"image_lines": 1000, "image_line_samples": 1000, "image_count": 5},
        {"image_lines": 800, "image_line_samples": 800, "image_count": 1},
    )
    assert result.unexpected_shapes == (
        {
            "product_id": "C_GEOMED",
            "vicar_lines": 800,
            "vicar_line_samples": 800,
            "pds_label_lines": 1000,
            "pds_label_line_samples": 1000,
            "label_matches_vicar": False,
        },
    )
    assert sum(row["image_count"] for row in result.daily_counts) == 4
    assert len(result.random_samples) == 3
    assert result.closest_approach_samples[0].product_id == "A_GEOMED"
    assert representative_connection.total_changes == before


def test_samples_are_deterministic_and_bounded(
    representative_connection: sqlite3.Connection,
) -> None:
    first = load_ingest_diagnostics(representative_connection, sample_size=3, seed=123)
    second = load_ingest_diagnostics(representative_connection, sample_size=3, seed=123)
    all_rows = load_ingest_diagnostics(
        representative_connection, sample_size=100, seed=999
    )

    assert first.random_samples == second.random_samples
    assert len(first.random_samples) == 3
    assert tuple(sample.product_id for sample in all_rows.random_samples) == (
        "A_GEOMED",
        "B_GEOMED",
        "C_GEOMED",
        "D_GEOMED",
        "E_GEOMED",
        "F_GEOMED",
    )
    assert len(all_rows.closest_approach_samples) == 4


def test_qc_diagnostics_count_individual_and_overlapping_reasons(
    representative_connection: sqlite3.Connection,
) -> None:
    before = representative_connection.total_changes

    result = load_qc_diagnostics(representative_connection, sample_size=10, seed=41)

    assert result.available
    assert result.total_images == 6
    assert result.qc_pending == 1
    assert result.exclusion_counts == (
        {"reason": "Hand flagged bad", "count": 2},
        {"reason": "Off target", "count": 2},
        {"reason": "Missing image time", "count": 2},
        {"reason": "Unexpected image shape", "count": 1},
        {"reason": "More than one reason", "count": 2},
    )
    overlaps = {
        row["reason_combination"]: row["image_count"] for row in result.overlap_counts
    }
    assert overlaps["Missing image time"] == 1
    assert overlaps["Hand flagged bad + Off target"] == 1
    assert overlaps["Off target + Missing image time + Unexpected image shape"] == 1
    assert sum(row["image_count"] for row in result.daily_counts) == 4
    excluded = {sample.product_id: sample.reasons for sample in result.excluded_samples}
    assert excluded["C_GEOMED"] == (
        "Off target",
        "Missing image time",
        "Unexpected image shape",
    )
    assert representative_connection.total_changes == before


def test_exclusion_reason_helper_ignores_pending_values() -> None:
    assert exclusion_reasons(
        {
            "is_hand_flagged_bad": 1,
            "is_saturn_target": 0,
            "has_image_time": None,
            "is_expected_shape": 1,
        }
    ) == ("Hand flagged bad", "Off target")


def test_missing_and_empty_tables_return_useful_empty_states(tmp_path: Path) -> None:
    connection = db.connect(tmp_path / "missing-table.sqlite")
    ingest_missing = load_ingest_diagnostics(connection)
    qc_missing = load_qc_diagnostics(connection)
    assert not ingest_missing.available
    assert "missing" in ingest_missing.message
    assert not qc_missing.available
    assert "missing" in qc_missing.message

    ingest.setup_schema(connection)
    ingest_empty = load_ingest_diagnostics(connection)
    qc_empty = load_qc_diagnostics(connection)
    assert ingest_empty.available and ingest_empty.total_images == 0
    assert "no images" in ingest_empty.message
    assert qc_empty.available and qc_empty.total_images == 0
    assert "no images" in qc_empty.message


def test_readonly_open_does_not_create_or_allow_mutation(tmp_path: Path) -> None:
    missing_path = tmp_path / "absent.sqlite"
    missing_connection, message = open_readonly_database(missing_path)
    assert missing_connection is None
    assert "not found" in message
    assert not missing_path.exists()

    writable = db.connect(tmp_path / "present.sqlite")
    ingest.setup_schema(writable)
    writable.close()
    readonly, message = open_readonly_database(tmp_path / "present.sqlite")
    assert message == ""
    assert readonly is not None
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        readonly.execute("DELETE FROM image_metadata")
    readonly.close()


def test_thumbnail_loading_is_deterministic_and_missing_safe(tmp_path: Path) -> None:
    image = np.arange(100, dtype=np.float32).reshape(10, 10)
    with (tmp_path / "A_GEOMED.pkl").open("wb") as stream:
        pickle.dump(image, stream, protocol=5)

    first, first_error = load_thumbnail("A_GEOMED", images_dir=tmp_path)
    second, second_error = load_thumbnail("A_GEOMED", images_dir=tmp_path)
    assert first_error is None
    assert second_error is None
    assert first is not None and second is not None
    assert np.array_equal(np.asarray(first), np.asarray(second))

    missing, missing_error = load_thumbnail("MISSING", images_dir=tmp_path)
    assert missing is None
    assert missing_error is not None and "Missing cached image" in missing_error
