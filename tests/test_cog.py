from __future__ import annotations

import pickle
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest

from voyager_flyby import config, db, pipeline
from voyager_flyby.stages import cog, ingest


def _connection(tmp_path: Path):
    connection = db.connect(tmp_path / "cache.sqlite")
    ingest.setup_schema(connection)
    return connection


def _insert_metadata(connection, product_id: str, *, is_used: int | None) -> None:
    connection.execute(
        """
        INSERT INTO image_metadata (
            product_id, instrument_name, image_time, pvl_json,
            image_lines, image_line_samples, is_used
        ) VALUES (?, 'ISS', ?, '{}', 1000, 1000, ?)
        """,
        (product_id, datetime(1980, 11, 12, tzinfo=UTC), is_used),
    )
    connection.commit()


def _write_image(images_dir: Path, product_id: str, image: object) -> Path:
    path = ingest.image_path(product_id, images_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as stream:
        pickle.dump(image, stream, protocol=5)
    return path


def _stored(connection, product_id: str):
    row = connection.execute(
        """
        SELECT cog_row, cog_col, cog_spread_px, cog_edge_dist_px
        FROM image_cog
        WHERE product_id = ?
        """,
        (product_id,),
    ).fetchone()
    return None if row is None else tuple(row)


def test_schema_is_nullable_and_has_no_confidence_column(tmp_path: Path) -> None:
    connection = _connection(tmp_path)
    cog.setup_schema(connection)
    cog.setup_schema(connection)

    columns = connection.execute("PRAGMA table_info(image_cog)").fetchall()
    assert tuple((row["name"], row["type"], row["notnull"]) for row in columns) == (
        ("product_id", "TEXT", 0),
        ("cog_row", "REAL", 0),
        ("cog_col", "REAL", 0),
        ("cog_spread_px", "REAL", 0),
        ("cog_edge_dist_px", "REAL", 0),
    )


def test_used_only_eligibility_is_sorted(tmp_path: Path) -> None:
    connection = _connection(tmp_path)
    _insert_metadata(connection, "USED_B", is_used=1)
    _insert_metadata(connection, "UNUSED", is_used=0)
    _insert_metadata(connection, "UNDECIDED", is_used=None)
    _insert_metadata(connection, "USED_A", is_used=1)

    assert cog.eligible_product_ids(connection) == ("USED_A", "USED_B")


def test_delta_has_exact_centroid_zero_spread_and_nearest_edge(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(config, "NORMALIZE_BORDER_MARGIN_PX", 0)
    monkeypatch.setattr(config, "NORMALIZE_PERCENTILES", (0.0, 100.0))
    image = np.zeros((5, 6), dtype=np.float32)
    image[1, 4] = 7.0

    assert cog.calculate_diagnostics(image) == (1.0, 4.0, 0.0, 1.0)


def test_uniform_box_has_correct_centroid_parenthesized_spread_and_edge(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(config, "NORMALIZE_BORDER_MARGIN_PX", 0)
    monkeypatch.setattr(config, "NORMALIZE_PERCENTILES", (0.0, 100.0))
    image = np.zeros((7, 7), dtype=np.float32)
    image[1:4, 2:6] = 1.0

    row, col, spread, edge = cog.calculate_diagnostics(image)

    assert row == pytest.approx(2.0)
    assert col == pytest.approx(3.5)
    assert spread == pytest.approx(np.sqrt(23.0 / 12.0))
    assert edge == pytest.approx(2.0)
    assert all(isinstance(value, float) for value in (row, col, spread, edge))


def test_off_center_gaussian_centroid_and_spread(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(config, "NORMALIZE_BORDER_MARGIN_PX", 0)
    monkeypatch.setattr(config, "NORMALIZE_PERCENTILES", (0.0, 100.0))
    rows, cols = np.indices((61, 71), dtype=np.float64)
    center = (17.25, 42.5)
    sigma = 4.0
    image = np.exp(
        -((rows - center[0]) ** 2 + (cols - center[1]) ** 2) / (2 * sigma**2)
    ).astype(np.float32)

    row, col, spread, edge = cog.calculate_diagnostics(image)

    assert row == pytest.approx(center[0], abs=0.01)
    assert col == pytest.approx(center[1], abs=0.01)
    assert spread == pytest.approx(np.sqrt(2.0) * sigma, abs=0.02)
    assert edge == pytest.approx(center[0], abs=0.01)


def test_percentile_roi_excludes_border_but_centroid_includes_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(config, "NORMALIZE_BORDER_MARGIN_PX", 1)
    monkeypatch.setattr(config, "NORMALIZE_PERCENTILES", (0.0, 100.0))
    image = np.zeros((5, 5), dtype=np.float32)
    image[2, 2] = 1.0
    image[0, 0] = 1000.0

    assert cog.calculate_diagnostics(image) == pytest.approx(
        (1.0, 1.0, np.sqrt(2.0), 1.0)
    )


@pytest.mark.parametrize(
    "image",
    [
        np.full((5, 5), 3.0, dtype=np.float32),
        np.full((5, 5), np.nan, dtype=np.float32),
        np.array([[0.0, 1.0], [2.0, np.inf]], dtype=np.float32),
        np.zeros((0, 0), dtype=np.float32),
        np.zeros((3,), dtype=np.float32),
    ],
)
def test_degenerate_or_nonfinite_images_return_all_nulls(
    image: np.ndarray, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(config, "NORMALIZE_BORDER_MARGIN_PX", 0)
    monkeypatch.setattr(config, "NORMALIZE_PERCENTILES", (0.0, 100.0))

    assert cog.calculate_diagnostics(image) == cog.NULL_DIAGNOSTICS


def test_zero_mass_after_valid_rescale_returns_all_nulls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(config, "NORMALIZE_BORDER_MARGIN_PX", 0)
    monkeypatch.setattr(config, "NORMALIZE_PERCENTILES", (0.0, 100.0))
    monkeypatch.setattr(np, "percentile", lambda *_args, **_kwargs: (1.0, 2.0))

    assert cog.calculate_diagnostics(np.zeros((4, 4))) == cog.NULL_DIAGNOSTICS


def test_run_persists_real_diagnostics_and_completion_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    connection = _connection(tmp_path)
    images_dir = tmp_path / "images"
    _insert_metadata(connection, "P1", is_used=1)
    image = np.zeros((5, 5), dtype=np.float32)
    image[3, 2] = 4.0
    _write_image(images_dir, "P1", image)
    monkeypatch.setattr(config, "NORMALIZE_BORDER_MARGIN_PX", 0)
    monkeypatch.setattr(config, "NORMALIZE_PERCENTILES", (0.0, 100.0))

    assert cog.run(images_dir=images_dir, connection=connection) == ("P1",)
    assert _stored(connection, "P1") == (3.0, 2.0, 0.0, 1.0)
    assert db.is_complete(connection, "cog", "P1")
    stored_types = connection.execute(
        """
        SELECT typeof(cog_row), typeof(cog_col),
               typeof(cog_spread_px), typeof(cog_edge_dist_px)
        FROM image_cog WHERE product_id = 'P1'
        """
    ).fetchone()
    assert tuple(stored_types) == ("real", "real", "real", "real")


@pytest.mark.parametrize("failure", ["missing", "corrupt", "not-array"])
def test_load_failure_persists_nulls_and_marks_attempt_complete(
    tmp_path: Path, failure: str
) -> None:
    connection = _connection(tmp_path)
    images_dir = tmp_path / "images"
    _insert_metadata(connection, "BROKEN", is_used=1)
    if failure == "corrupt":
        path = ingest.image_path("BROKEN", images_dir)
        path.parent.mkdir(parents=True)
        path.write_bytes(b"not a pickle")
    elif failure == "not-array":
        _write_image(images_dir, "BROKEN", {"not": "an array"})

    assert cog.run(images_dir=images_dir, connection=connection) == ("BROKEN",)
    assert _stored(connection, "BROKEN") == cog.NULL_DIAGNOSTICS
    assert db.is_complete(connection, "cog", "BROKEN")


def test_run_processes_only_used_images(tmp_path: Path) -> None:
    connection = _connection(tmp_path)
    images_dir = tmp_path / "images"
    _insert_metadata(connection, "USED", is_used=1)
    _insert_metadata(connection, "UNUSED", is_used=0)
    _insert_metadata(connection, "UNDECIDED", is_used=None)
    _write_image(images_dir, "USED", np.full((1000, 1000), 17.0, dtype=np.float32))

    assert cog.run(images_dir=images_dir, connection=connection) == ("USED",)
    assert connection.execute("SELECT COUNT(*) FROM image_cog").fetchone()[0] == 1
    assert db.completed_product_ids(connection, "cog") == {"USED"}


def test_second_run_skips_and_dirty_rerun_recalculates_one_product(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    connection = _connection(tmp_path)
    images_dir = tmp_path / "images"
    monkeypatch.setattr(config, "NORMALIZE_BORDER_MARGIN_PX", 0)
    monkeypatch.setattr(config, "NORMALIZE_PERCENTILES", (0.0, 100.0))
    for product_id, location in (("P1", (1, 1)), ("P2", (2, 2))):
        _insert_metadata(connection, product_id, is_used=1)
        image = np.zeros((4, 4), dtype=np.float32)
        image[location] = 1.0
        _write_image(images_dir, product_id, image)
    assert cog.run(images_dir=images_dir, connection=connection) == ("P1", "P2")

    changed = np.zeros((4, 4), dtype=np.float32)
    changed[0, 3] = 1.0
    _write_image(images_dir, "P1", changed)
    _write_image(images_dir, "P2", changed)
    assert cog.run(images_dir=images_dir, connection=connection) == ()
    assert pipeline.mark_dirty("cog", "P1", connection=connection) == (
        pipeline.DirtyMarker("cog", "P1"),
    )
    assert cog.run(images_dir=images_dir, connection=connection) == ("P1",)
    assert _stored(connection, "P1") == (0.0, 3.0, 0.0, 0.0)
    assert _stored(connection, "P2") == (2.0, 2.0, 0.0, 1.0)


def test_output_and_completion_marker_are_atomic(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    connection = _connection(tmp_path)
    images_dir = tmp_path / "images"
    _insert_metadata(connection, "P1", is_used=1)
    _write_image(images_dir, "P1", np.ones((1000, 1000), dtype=np.float32))

    def fail_completion(*_args, **_kwargs):
        raise RuntimeError("simulated state-write failure")

    monkeypatch.setattr(pipeline.db, "record_completion", fail_completion)
    with pytest.raises(RuntimeError, match="simulated state-write failure"):
        cog.run(images_dir=images_dir, connection=connection)

    assert _stored(connection, "P1") is None
    assert not db.is_complete(connection, "cog", "P1")
