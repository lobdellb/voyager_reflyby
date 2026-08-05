"""Tests for center-of-gravity image diagnostics."""

from __future__ import annotations

import math
import pickle
import sqlite3
from collections.abc import Iterable, Sequence
from pathlib import Path

import numpy as np
import pytest

from voyager_flyby import config
from voyager_flyby.db import list_completed_product_ids
from voyager_flyby.pipeline import BaseStage, Pipeline
from voyager_flyby.stages import cog as cog_module
from voyager_flyby.stages.cog import (
    NULL_DIAGNOSTICS,
    CogDiagnostics,
    CogStage,
    compute_cog,
)
from voyager_flyby.stages.ingest import IngestStage


class ExistingIngestStage(BaseStage):
    """An ingest dependency that preserves synthetic metadata."""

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
    """A QC dependency that preserves precomputed inclusion flags."""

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


def cog_pipeline(stage: CogStage) -> Pipeline:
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


def diagnostic_rows(
    connection: sqlite3.Connection,
) -> dict[str, tuple[float | None, ...]]:
    rows = connection.execute("SELECT * FROM image_cog ORDER BY product_id")
    return {
        row["product_id"]: (
            row["cog_row"],
            row["cog_col"],
            row["cog_spread_px"],
            row["cog_edge_dist_px"],
        )
        for row in rows
    }


@pytest.fixture(autouse=True)
def exact_test_rescaling(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "NORMALIZE_PERCENTILES", (0.0, 100.0))
    monkeypatch.setattr(config, "NORMALIZE_BORDER_MARGIN_PX", 0)


def test_delta_has_exact_centroid_zero_spread_and_edge_distance() -> None:
    image = np.zeros((7, 9), dtype=np.float32)
    image[2, 6] = 1.0

    assert compute_cog(image) == CogDiagnostics(2.0, 6.0, 0.0, 2.0)


@pytest.mark.parametrize(
    ("shape", "row_slice", "col_slice", "expected"),
    [
        (
            (11, 11),
            slice(4, 7),
            slice(4, 7),
            CogDiagnostics(5.0, 5.0, math.sqrt(4.0 / 3.0), 5.0),
        ),
        (
            (12, 14),
            slice(1, 4),
            slice(8, 12),
            CogDiagnostics(2.0, 9.5, math.sqrt(23.0 / 12.0), 2.0),
        ),
    ],
)
def test_centered_and_off_center_uniform_boxes(
    shape: tuple[int, int],
    row_slice: slice,
    col_slice: slice,
    expected: CogDiagnostics,
) -> None:
    image = np.zeros(shape, dtype=np.float32)
    image[row_slice, col_slice] = 1.0

    result = compute_cog(image)

    assert result.cog_row == pytest.approx(expected.cog_row)
    assert result.cog_col == pytest.approx(expected.cog_col)
    assert result.cog_spread_px == pytest.approx(expected.cog_spread_px)
    assert result.cog_edge_dist_px == pytest.approx(expected.cog_edge_dist_px)


def test_off_center_gaussian_has_expected_centroid_and_radial_spread() -> None:
    rows, cols = np.indices((101, 101), dtype=np.float64)
    center_row, center_col, sigma = 32.0, 68.0, 4.0
    image = np.exp(
        -((rows - center_row) ** 2 + (cols - center_col) ** 2) / (2.0 * sigma**2)
    ).astype(np.float32)

    result = compute_cog(image)

    assert result.cog_row == pytest.approx(center_row, abs=1e-6)
    assert result.cog_col == pytest.approx(center_col, abs=1e-6)
    assert result.cog_spread_px == pytest.approx(math.sqrt(2.0) * sigma, rel=1e-6)
    assert result.cog_edge_dist_px == pytest.approx(32.0, abs=1e-6)


def test_border_is_excluded_from_percentiles_but_included_in_full_frame_mass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(config, "NORMALIZE_BORDER_MARGIN_PX", 1)
    image = np.zeros((7, 7), dtype=np.float32)
    image[3, 3] = 10.0
    image[0, 0] = 1000.0

    result = compute_cog(image)

    assert result.cog_row == pytest.approx(1.5)
    assert result.cog_col == pytest.approx(1.5)
    assert result.cog_spread_px == pytest.approx(math.sqrt(4.5))
    assert result.cog_edge_dist_px == pytest.approx(1.5)


@pytest.mark.parametrize(
    "image",
    [
        np.full((5, 5), 7.0, dtype=np.float32),
        np.full((5, 5), np.nan, dtype=np.float32),
    ],
)
def test_zero_or_nonfinite_threshold_mass_produces_nulls(image: np.ndarray) -> None:
    assert compute_cog(image) == NULL_DIAGNOSTICS


def test_explicit_nonfinite_scaled_mass_produces_nulls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        cog_module,
        "rescale_float",
        lambda image, p01, p99: np.full(np.shape(image), np.nan, dtype=np.float32),
    )

    assert compute_cog(np.arange(9, dtype=np.float32).reshape(3, 3)) == (
        NULL_DIAGNOSTICS
    )


def test_schema_used_filter_and_stage_state(
    db_connection: sqlite3.Connection, tmp_path: Path
) -> None:
    IngestStage().setup(db_connection)
    insert_metadata(db_connection, "USED", is_used=1)
    insert_metadata(db_connection, "UNUSED", is_used=0)
    insert_metadata(db_connection, "UNDECIDED", is_used=None)
    db_connection.commit()
    images_dir = tmp_path / "images"
    image = np.zeros((7, 9), dtype=np.float32)
    image[2, 6] = 1.0
    write_image(images_dir, "USED", image)
    stage = CogStage(images_dir=images_dir)

    result = cog_pipeline(stage).run(db_connection, "cog")

    assert result[-1].processed_product_ids == ("USED",)
    columns = db_connection.execute("PRAGMA table_info(image_cog)").fetchall()
    assert [column["name"] for column in columns] == [
        "product_id",
        "cog_row",
        "cog_col",
        "cog_spread_px",
        "cog_edge_dist_px",
    ]
    assert diagnostic_rows(db_connection) == {"USED": (2.0, 6.0, 0.0, 2.0)}
    assert list_completed_product_ids(db_connection, "cog") == ["USED"]
    assert (
        db_connection.execute(
            "SELECT 1 FROM sqlite_master WHERE name = 'histogram_norm'"
        ).fetchone()
        is None
    )


def test_load_failure_zero_mass_and_nonfinite_image_complete_and_continue(
    db_connection: sqlite3.Connection,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    IngestStage().setup(db_connection)
    for product_id in ("CORRUPT", "FLAT", "GOOD", "MISSING", "NONFINITE"):
        insert_metadata(db_connection, product_id, is_used=1)
    db_connection.commit()
    images_dir = tmp_path / "images"
    images_dir.mkdir()
    (images_dir / "CORRUPT.pkl").write_bytes(b"not a pickle")
    write_image(images_dir, "FLAT", np.ones((5, 5), dtype=np.float32))
    good = np.zeros((5, 5), dtype=np.float32)
    good[1, 3] = 1.0
    write_image(images_dir, "GOOD", good)
    write_image(
        images_dir,
        "NONFINITE",
        np.full((5, 5), np.nan, dtype=np.float32),
    )
    stage = CogStage(images_dir=images_dir)

    with caplog.at_level("WARNING", logger=cog_module.__name__):
        result = cog_pipeline(stage).run(db_connection, "cog")

    assert result[-1].processed_product_ids == (
        "CORRUPT",
        "FLAT",
        "GOOD",
        "MISSING",
        "NONFINITE",
    )
    assert diagnostic_rows(db_connection) == {
        "CORRUPT": (None, None, None, None),
        "FLAT": (None, None, None, None),
        "GOOD": (1.0, 3.0, 0.0, 1.0),
        "MISSING": (None, None, None, None),
        "NONFINITE": (None, None, None, None),
    }
    assert list_completed_product_ids(db_connection, "cog") == [
        "CORRUPT",
        "FLAT",
        "GOOD",
        "MISSING",
        "NONFINITE",
    ]
    assert "CORRUPT.pkl" in caplog.text
    assert "MISSING.pkl" in caplog.text


def test_second_run_noop_and_dirty_product_recomputes_selectively(
    db_connection: sqlite3.Connection,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    IngestStage().setup(db_connection)
    insert_metadata(db_connection, "A", is_used=1)
    insert_metadata(db_connection, "B", is_used=1)
    db_connection.commit()
    images_dir = tmp_path / "images"
    first_a = np.zeros((5, 5), dtype=np.float32)
    first_a[1, 1] = 1.0
    image_b = np.zeros((5, 5), dtype=np.float32)
    image_b[2, 2] = 1.0
    write_image(images_dir, "A", first_a)
    write_image(images_dir, "B", image_b)
    stage = CogStage(images_dir=images_dir)
    pipeline = cog_pipeline(stage)
    real_load = cog_module._load_image
    loaded: list[Path] = []

    def recording_load(path: Path) -> np.ndarray:
        loaded.append(path)
        return real_load(path)

    monkeypatch.setattr(cog_module, "_load_image", recording_load)

    first = pipeline.run(db_connection, "cog")
    second = pipeline.run(db_connection, "cog")
    changed_a = np.zeros((5, 5), dtype=np.float32)
    changed_a[3, 3] = 1.0
    write_image(images_dir, "A", changed_a)
    pipeline.mark_dirty(db_connection, "cog", product_id="A")
    dirty = pipeline.run(db_connection, "cog")

    assert first[-1].processed_product_ids == ("A", "B")
    assert second[-1].processed_product_ids == ()
    assert dirty[-1].processed_product_ids == ("A",)
    assert loaded == [
        images_dir / "A.pkl",
        images_dir / "B.pkl",
        images_dir / "A.pkl",
    ]
    assert diagnostic_rows(db_connection) == {
        "A": (3.0, 3.0, 0.0, 1.0),
        "B": (2.0, 2.0, 0.0, 2.0),
    }


def test_diagnostics_and_state_roll_back_together(
    db_connection: sqlite3.Connection,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    IngestStage().setup(db_connection)
    insert_metadata(db_connection, "A", is_used=1)
    db_connection.commit()
    images_dir = tmp_path / "images"
    image = np.zeros((5, 5), dtype=np.float32)
    image[2, 2] = 1.0
    write_image(images_dir, "A", image)
    stage = CogStage(images_dir=images_dir)
    stage.setup(db_connection)
    monkeypatch.setattr(
        cog_module,
        "mark_complete",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("state failure")),
    )

    with pytest.raises(RuntimeError, match="state failure"):
        stage.process(db_connection, ("A",))

    assert diagnostic_rows(db_connection) == {}
    assert list_completed_product_ids(db_connection, "cog") == []
