"""Tests for full-table image quality control."""

from __future__ import annotations

import itertools
import json
import sqlite3
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from pathlib import Path

import pytest

from voyager_flyby import config
from voyager_flyby.db import list_completed_product_ids, mark_complete
from voyager_flyby.pipeline import BaseStage, Pipeline
from voyager_flyby.stages import qc as qc_module
from voyager_flyby.stages.ingest import IngestStage
from voyager_flyby.stages.qc import QcError, QcStage, _load_bad_product_ids

QC_COLUMNS = (
    "is_hand_flagged_bad",
    "is_saturn_target",
    "has_image_time",
    "is_expected_shape",
    "is_used",
)


class ExistingMetadataStage(BaseStage):
    """An ingest dependency that leaves preloaded synthetic metadata alone."""

    name = "ingest"

    def input_product_ids(self, connection: sqlite3.Connection) -> Iterable[str]:
        del connection
        return ()

    def process(
        self, connection: sqlite3.Connection, product_ids: Sequence[str]
    ) -> None:
        del connection, product_ids
        raise AssertionError("synthetic ingest has no pending work")


def insert_metadata(
    connection: sqlite3.Connection,
    product_id: str,
    *,
    target_name: str | None = "SATURN",
    image_time: datetime | None = datetime(1980, 11, 12, tzinfo=UTC),
    shape: tuple[int | None, int | None] = config.INGEST_EXPECTED_SHAPE,
) -> None:
    connection.execute(
        """
        INSERT INTO image_metadata (
          product_id, target_name, instrument_name, image_time, pvl_json,
          image_lines, image_line_samples
        ) VALUES (?, ?, ?, ?, '{}', ?, ?)
        """,
        (
            product_id,
            target_name,
            config.INSTRUMENT_NA,
            image_time,
            shape[0],
            shape[1],
        ),
    )


def write_bad_list(path: Path, values: object) -> Path:
    path.write_text(json.dumps(values), encoding="utf-8")
    return path


def qc_pipeline(stage: QcStage) -> Pipeline:
    return Pipeline([ExistingMetadataStage(), stage])


def qc_values(connection: sqlite3.Connection) -> dict[str, tuple[int, ...]]:
    rows = connection.execute(
        f"SELECT product_id, {', '.join(QC_COLUMNS)} "
        "FROM image_metadata ORDER BY product_id"
    )
    return {
        row["product_id"]: tuple(row[column] for column in QC_COLUMNS) for row in rows
    }


def test_complete_qc_truth_table_and_per_product_state(
    db_connection: sqlite3.Connection, tmp_path: Path
) -> None:
    IngestStage().setup(db_connection)
    bad_ids: list[str] = []
    expected: dict[str, tuple[int, ...]] = {}
    for index, (bad, saturn, timed, expected_shape) in enumerate(
        itertools.product((False, True), repeat=4)
    ):
        product_id = f"P{index:02d}"
        insert_metadata(
            db_connection,
            product_id,
            target_name="SATURN" if saturn else "IAPETUS",
            image_time=(datetime(1980, 11, 12, tzinfo=UTC) if timed else None),
            shape=config.INGEST_EXPECTED_SHAPE if expected_shape else (800, 800),
        )
        if bad:
            bad_ids.append(f"{product_id}.IMG")
        expected[product_id] = (
            int(bad),
            int(saturn),
            int(timed),
            int(expected_shape),
            int(not bad and saturn and timed and expected_shape),
        )
    db_connection.commit()
    stage = QcStage(bad_images_path=write_bad_list(tmp_path / "bad.json", bad_ids))

    result = qc_pipeline(stage).run(db_connection, "qc")

    assert result[-1].processed_product_ids == tuple(sorted(expected))
    assert qc_values(db_connection) == expected
    assert list_completed_product_ids(db_connection, "qc") == sorted(expected)


def test_null_target_and_null_dimensions_are_false(
    db_connection: sqlite3.Connection, tmp_path: Path
) -> None:
    IngestStage().setup(db_connection)
    insert_metadata(db_connection, "NULL_TARGET", target_name=None)
    insert_metadata(db_connection, "NULL_LINES", shape=(None, 1000))
    insert_metadata(db_connection, "NULL_SAMPLES", shape=(1000, None))
    db_connection.commit()
    stage = QcStage(bad_images_path=write_bad_list(tmp_path / "bad.json", []))

    qc_pipeline(stage).run(db_connection, "qc")

    assert qc_values(db_connection) == {
        "NULL_LINES": (0, 1, 1, 0, 0),
        "NULL_SAMPLES": (0, 1, 1, 0, 0),
        "NULL_TARGET": (0, 0, 1, 1, 0),
    }


def test_otherwise_valid_offsize_and_untimed_saturn_rows_are_unused(
    db_connection: sqlite3.Connection, tmp_path: Path
) -> None:
    IngestStage().setup(db_connection)
    insert_metadata(db_connection, "OFFSIZE_SATURN", shape=(800, 800))
    insert_metadata(db_connection, "UNTIMED_SATURN", image_time=None)
    db_connection.commit()
    stage = QcStage(bad_images_path=write_bad_list(tmp_path / "bad.json", []))

    qc_pipeline(stage).run(db_connection, "qc")

    assert qc_values(db_connection) == {
        "OFFSIZE_SATURN": (0, 1, 1, 0, 0),
        "UNTIMED_SATURN": (0, 1, 0, 1, 0),
    }


def test_single_dirty_product_triggers_full_table_recalculation(
    db_connection: sqlite3.Connection, tmp_path: Path
) -> None:
    IngestStage().setup(db_connection)
    insert_metadata(db_connection, "A")
    insert_metadata(db_connection, "B", target_name="IAPETUS")
    db_connection.commit()
    stage = QcStage(bad_images_path=write_bad_list(tmp_path / "bad.json", []))
    pipeline = qc_pipeline(stage)
    pipeline.run(db_connection, "qc")

    old_timestamp = datetime(2000, 1, 1, tzinfo=UTC)
    db_connection.execute("UPDATE image_metadata SET is_used = NULL")
    db_connection.execute(
        "UPDATE pipeline_state SET completed_at = ? "
        "WHERE stage = 'qc' AND product_id = 'B'",
        (old_timestamp,),
    )
    db_connection.commit()
    pipeline.mark_dirty(db_connection, "qc", product_id="A")

    result = pipeline.run(db_connection, "qc")

    assert result[-1].processed_product_ids == ("A",)
    assert qc_values(db_connection) == {
        "A": (0, 1, 1, 1, 1),
        "B": (0, 0, 1, 1, 0),
    }
    refreshed = db_connection.execute(
        "SELECT completed_at FROM pipeline_state "
        "WHERE stage = 'qc' AND product_id = 'B'"
    ).fetchone()[0]
    assert refreshed > old_timestamp


def test_second_run_is_noop_and_does_not_reload_bad_list(
    db_connection: sqlite3.Connection,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    IngestStage().setup(db_connection)
    insert_metadata(db_connection, "A")
    db_connection.commit()
    path = write_bad_list(tmp_path / "bad.json", [])
    stage = QcStage(bad_images_path=path)
    pipeline = qc_pipeline(stage)
    original_load = qc_module._load_bad_product_ids
    loaded: list[Path] = []

    def recording_load(candidate: Path) -> frozenset[str]:
        loaded.append(candidate)
        return original_load(candidate)

    monkeypatch.setattr(qc_module, "_load_bad_product_ids", recording_load)

    first = pipeline.run(db_connection, "qc")
    second = pipeline.run(db_connection, "qc")

    assert first[-1].processed_product_ids == ("A",)
    assert second[-1].processed_product_ids == ()
    assert loaded == [path]


def test_database_and_state_updates_roll_back_together(
    db_connection: sqlite3.Connection,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    IngestStage().setup(db_connection)
    insert_metadata(db_connection, "A")
    insert_metadata(db_connection, "B")
    db_connection.commit()
    stage = QcStage(bad_images_path=write_bad_list(tmp_path / "bad.json", []))
    real_mark_complete = mark_complete
    calls = 0

    def fail_on_second(
        connection: sqlite3.Connection, stage_name: str, product_id: str
    ) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("injected state failure")
        real_mark_complete(connection, stage_name, product_id)

    monkeypatch.setattr(qc_module, "mark_complete", fail_on_second)

    with pytest.raises(RuntimeError, match="injected state failure"):
        stage.process(db_connection, ("A", "B"))

    assert qc_values(db_connection) == {
        "A": (None, None, None, None, None),
        "B": (None, None, None, None, None),
    }
    assert list_completed_product_ids(db_connection, "qc") == []


def test_checked_in_bad_list_is_valid_and_canonicalized() -> None:
    product_ids = _load_bad_product_ids(config.SATURN_BAD_IMAGES_JSON)

    assert "C3473306_GEOMED" in product_ids
    assert all(not product_id.endswith(".IMG") for product_id in product_ids)


@pytest.mark.parametrize(
    ("contents", "message"),
    [
        ({"A": True}, "must be a JSON list"),
        ([1], "entry 0 must be a string"),
        ([".IMG"], "invalid bad-image product ID"),
        (["../A.IMG"], "invalid bad-image product ID"),
        (["A.img"], "invalid bad-image product ID"),
        (["A", "A.IMG"], "duplicate bad-image product ID"),
    ],
)
def test_bad_list_validation_rejects_invalid_or_duplicate_entries(
    tmp_path: Path, contents: object, message: str
) -> None:
    path = write_bad_list(tmp_path / "bad.json", contents)

    with pytest.raises(QcError, match=message):
        _load_bad_product_ids(path)


@pytest.mark.parametrize("text", ["not json", "["])
def test_bad_list_validation_wraps_invalid_json(tmp_path: Path, text: str) -> None:
    path = tmp_path / "bad.json"
    path.write_text(text, encoding="utf-8")

    with pytest.raises(QcError, match="cannot load bad-image list"):
        _load_bad_product_ids(path)
