"""Tests for the resumable histogram-normalization stage."""

from __future__ import annotations

import pickle
import sqlite3
from collections.abc import Iterable, Sequence
from pathlib import Path

import numpy as np
import pytest

from voyager_flyby import config
from voyager_flyby.db import list_completed_product_ids
from voyager_flyby.pipeline import BaseStage, Pipeline
from voyager_flyby.stages import normalize as normalize_module
from voyager_flyby.stages.ingest import IngestStage
from voyager_flyby.stages.normalize import NormalizeStage


class ExistingIngestStage(BaseStage):
    """An ingest dependency that leaves synthetic metadata alone."""

    name = "ingest"

    def input_product_ids(self, connection: sqlite3.Connection) -> Iterable[str]:
        del connection
        return ()

    def process(
        self, connection: sqlite3.Connection, product_ids: Sequence[str]
    ) -> None:
        del connection, product_ids
        raise AssertionError("synthetic ingest has no pending work")


class ExistingQcStage(BaseStage):
    """A QC dependency that leaves precomputed flags alone."""

    name = "qc"
    depends_on = ("ingest",)

    def input_product_ids(self, connection: sqlite3.Connection) -> Iterable[str]:
        del connection
        return ()

    def process(
        self, connection: sqlite3.Connection, product_ids: Sequence[str]
    ) -> None:
        del connection, product_ids
        raise AssertionError("synthetic QC has no pending work")


def normalization_pipeline(stage: NormalizeStage) -> Pipeline:
    return Pipeline([ExistingIngestStage(), ExistingQcStage(), stage])


def insert_metadata(
    connection: sqlite3.Connection, product_id: str, *, is_used: int | None
) -> None:
    connection.execute(
        """
        INSERT INTO image_metadata (
          product_id, instrument_name, pvl_json, image_lines,
          image_line_samples, is_used
        ) VALUES (?, ?, '{}', 1000, 1000, ?)
        """,
        (product_id, config.INSTRUMENT_NA, is_used),
    )


def write_image(images_dir: Path, product_id: str, image: np.ndarray) -> Path:
    images_dir.mkdir(parents=True, exist_ok=True)
    path = images_dir / f"{product_id}.pkl"
    with path.open("wb") as stream:
        pickle.dump(image.astype(np.float32), stream, protocol=5)
    return path


def thresholds(connection: sqlite3.Connection) -> dict[str, tuple[float, float]]:
    rows = connection.execute(
        "SELECT product_id, p01, p99 FROM histogram_norm ORDER BY product_id"
    )
    return {row["product_id"]: (row["p01"], row["p99"]) for row in rows}


def test_stage_stores_known_roi_thresholds_and_ignores_unused_rows(
    db_connection: sqlite3.Connection,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    IngestStage().setup(db_connection)
    insert_metadata(db_connection, "USED", is_used=1)
    insert_metadata(db_connection, "UNUSED", is_used=0)
    insert_metadata(db_connection, "UNDECIDED", is_used=None)
    db_connection.commit()
    images_dir = tmp_path / "images"
    used_image = np.arange(36, dtype=np.float32).reshape(6, 6)
    # An extreme border proves the stage uses the configured cropped ROI.
    used_image[0, :] = -1000.0
    used_image[-1, :] = 1000.0
    used_image[:, 0] = -1000.0
    used_image[:, -1] = 1000.0
    write_image(images_dir, "USED", used_image)
    monkeypatch.setattr(config, "NORMALIZE_PERCENTILES", (25.0, 75.0))
    monkeypatch.setattr(config, "NORMALIZE_BORDER_MARGIN_PX", 1)
    stage = NormalizeStage(images_dir=images_dir)

    result = normalization_pipeline(stage).run(db_connection, "normalize")

    assert result[-1].processed_product_ids == ("USED",)
    assert thresholds(db_connection) == {"USED": pytest.approx((12.25, 22.75))}
    assert list_completed_product_ids(db_connection, "normalize") == ["USED"]
    assert sorted(path.name for path in images_dir.iterdir()) == ["USED.pkl"]


def test_second_run_is_noop_and_does_not_reload_pickle(
    db_connection: sqlite3.Connection,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    IngestStage().setup(db_connection)
    insert_metadata(db_connection, "A", is_used=1)
    db_connection.commit()
    images_dir = tmp_path / "images"
    write_image(images_dir, "A", np.arange(100, dtype=np.float32).reshape(10, 10))
    monkeypatch.setattr(config, "NORMALIZE_BORDER_MARGIN_PX", 1)
    stage = NormalizeStage(images_dir=images_dir)
    pipeline = normalization_pipeline(stage)
    real_load = normalize_module._load_image
    loaded: list[Path] = []

    def recording_load(path: Path) -> np.ndarray:
        loaded.append(path)
        return real_load(path)

    monkeypatch.setattr(normalize_module, "_load_image", recording_load)

    first = pipeline.run(db_connection, "normalize")
    second = pipeline.run(db_connection, "normalize")

    assert first[-1].processed_product_ids == ("A",)
    assert second[-1].processed_product_ids == ()
    assert loaded == [images_dir / "A.pkl"]


def test_dirty_product_recomputes_only_that_product(
    db_connection: sqlite3.Connection,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    IngestStage().setup(db_connection)
    insert_metadata(db_connection, "A", is_used=1)
    insert_metadata(db_connection, "B", is_used=1)
    db_connection.commit()
    images_dir = tmp_path / "images"
    write_image(images_dir, "A", np.arange(100, dtype=np.float32).reshape(10, 10))
    write_image(images_dir, "B", np.arange(100, dtype=np.float32).reshape(10, 10))
    monkeypatch.setattr(config, "NORMALIZE_BORDER_MARGIN_PX", 1)
    stage = NormalizeStage(images_dir=images_dir)
    pipeline = normalization_pipeline(stage)
    pipeline.run(db_connection, "normalize")

    before = thresholds(db_connection)
    write_image(images_dir, "A", np.full((10, 10), 42.0, dtype=np.float32))
    dirty = pipeline.mark_dirty(db_connection, "normalize", product_id="A")
    result = pipeline.run(db_connection, "normalize")

    assert dirty.deleted_by_stage == (("normalize", 1),)
    assert result[-1].processed_product_ids == ("A",)
    assert thresholds(db_connection)["A"] == (42.0, 42.0)
    assert thresholds(db_connection)["B"] == before["B"]


def test_threshold_and_state_update_roll_back_together(
    db_connection: sqlite3.Connection,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    IngestStage().setup(db_connection)
    insert_metadata(db_connection, "A", is_used=1)
    db_connection.commit()
    images_dir = tmp_path / "images"
    write_image(images_dir, "A", np.ones((1000, 1000), dtype=np.float32))
    stage = NormalizeStage(images_dir=images_dir)

    def fail_state(
        connection: sqlite3.Connection, stage_name: str, product_id: str
    ) -> None:
        del connection, stage_name, product_id
        raise RuntimeError("injected state failure")

    monkeypatch.setattr(normalize_module, "mark_complete", fail_state)
    stage.setup(db_connection)

    with pytest.raises(RuntimeError, match="injected state failure"):
        stage.process(db_connection, ("A",))

    assert thresholds(db_connection) == {}
    assert list_completed_product_ids(db_connection, "normalize") == []


def test_missing_pickle_fails_without_completion(
    db_connection: sqlite3.Connection, tmp_path: Path
) -> None:
    IngestStage().setup(db_connection)
    insert_metadata(db_connection, "A", is_used=1)
    db_connection.commit()
    stage = NormalizeStage(images_dir=tmp_path / "images")
    stage.setup(db_connection)

    with pytest.raises(FileNotFoundError):
        stage.process(db_connection, ("A",))

    assert thresholds(db_connection) == {}
    assert list_completed_product_ids(db_connection, "normalize") == []
