from __future__ import annotations

import pickle
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest

from voyager_flyby import config, db, pipeline
from voyager_flyby.stages import ingest, normalize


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


def _write_image(images_dir: Path, product_id: str, image: np.ndarray) -> Path:
    path = ingest.image_path(product_id, images_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as stream:
        pickle.dump(image, stream, protocol=5)
    return path


def _thresholds(connection, product_id: str) -> tuple[float, float] | None:
    row = connection.execute(
        "SELECT p01, p99 FROM histogram_norm WHERE product_id = ?", (product_id,)
    ).fetchone()
    return None if row is None else (row["p01"], row["p99"])


def test_schema_and_used_only_eligibility_match_contract(tmp_path: Path) -> None:
    connection = _connection(tmp_path)
    _insert_metadata(connection, "USED_B", is_used=1)
    _insert_metadata(connection, "UNUSED", is_used=0)
    _insert_metadata(connection, "UNDECIDED", is_used=None)
    _insert_metadata(connection, "USED_A", is_used=1)

    normalize.setup_schema(connection)
    normalize.setup_schema(connection)

    columns = connection.execute("PRAGMA table_info(histogram_norm)").fetchall()
    assert tuple((row["name"], row["type"]) for row in columns) == (
        ("product_id", "TEXT"),
        ("p01", "REAL"),
        ("p99", "REAL"),
    )
    assert normalize.eligible_product_ids(connection) == ("USED_A", "USED_B")


def test_calculate_thresholds_uses_only_border_trimmed_roi(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(config, "NORMALIZE_BORDER_MARGIN_PX", 1)
    monkeypatch.setattr(config, "NORMALIZE_PERCENTILES", (0.0, 100.0))
    image = np.full((5, 5), 1000.0, dtype=np.float32)
    image[1:-1, 1:-1] = np.arange(9, dtype=np.float32).reshape(3, 3)

    assert normalize.calculate_thresholds(image) == (0.0, 8.0)


def test_run_stores_exact_known_percentiles_and_completion_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    connection = _connection(tmp_path)
    images_dir = tmp_path / "images"
    _insert_metadata(connection, "P1", is_used=1)
    image = np.full((6, 6), -500.0, dtype=np.float32)
    image[1:-1, 1:-1] = np.arange(16, dtype=np.float32).reshape(4, 4)
    _write_image(images_dir, "P1", image)
    monkeypatch.setattr(config, "NORMALIZE_BORDER_MARGIN_PX", 1)
    monkeypatch.setattr(config, "NORMALIZE_PERCENTILES", (25.0, 75.0))

    assert normalize.run(images_dir=images_dir, connection=connection) == ("P1",)

    expected = np.percentile(np.arange(16, dtype=np.float32), (25.0, 75.0))
    row = connection.execute(
        "SELECT product_id, p01, p99 FROM histogram_norm"
    ).fetchone()
    assert tuple(row) == ("P1", float(expected[0]), float(expected[1]))
    assert db.is_complete(connection, "normalize", "P1")


def test_run_processes_only_used_images(tmp_path: Path) -> None:
    connection = _connection(tmp_path)
    images_dir = tmp_path / "images"
    used = np.arange(1_000_000, dtype=np.float32).reshape(1000, 1000)
    _insert_metadata(connection, "USED", is_used=1)
    _insert_metadata(connection, "UNUSED", is_used=0)
    _insert_metadata(connection, "UNDECIDED", is_used=None)
    _write_image(images_dir, "USED", used)

    assert normalize.run(images_dir=images_dir, connection=connection) == ("USED",)
    assert connection.execute("SELECT COUNT(*) FROM histogram_norm").fetchone()[0] == 1
    assert db.completed_product_ids(connection, "normalize") == {"USED"}


def test_flat_image_preserves_equal_measured_thresholds(tmp_path: Path) -> None:
    connection = _connection(tmp_path)
    images_dir = tmp_path / "images"
    _insert_metadata(connection, "FLAT", is_used=1)
    _write_image(images_dir, "FLAT", np.full((1000, 1000), 17.25, dtype=np.float32))

    assert normalize.run(images_dir=images_dir, connection=connection) == ("FLAT",)
    assert _thresholds(connection, "FLAT") == (17.25, 17.25)


def test_second_run_skips_completed_product_without_loading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    connection = _connection(tmp_path)
    images_dir = tmp_path / "images"
    _insert_metadata(connection, "P1", is_used=1)
    _write_image(images_dir, "P1", np.zeros((1000, 1000), dtype=np.float32))
    assert normalize.run(images_dir=images_dir, connection=connection) == ("P1",)

    def fail_load(*_args, **_kwargs):
        raise AssertionError("completed normalization should not load its image")

    monkeypatch.setattr(normalize, "_load_image", fail_load)
    assert normalize.run(images_dir=images_dir, connection=connection) == ()


def test_one_product_dirty_recalculates_only_that_product(tmp_path: Path) -> None:
    connection = _connection(tmp_path)
    images_dir = tmp_path / "images"
    for product_id, value in (("P1", 1.0), ("P2", 2.0)):
        _insert_metadata(connection, product_id, is_used=1)
        _write_image(
            images_dir,
            product_id,
            np.full((1000, 1000), value, dtype=np.float32),
        )
    assert normalize.run(images_dir=images_dir, connection=connection) == ("P1", "P2")

    _write_image(images_dir, "P1", np.full((1000, 1000), 11.0, dtype=np.float32))
    _write_image(images_dir, "P2", np.full((1000, 1000), 22.0, dtype=np.float32))
    assert pipeline.mark_dirty("normalize", "P1", connection=connection) == (
        pipeline.DirtyMarker("normalize", "P1"),
    )
    assert normalize.run(images_dir=images_dir, connection=connection) == ("P1",)
    assert _thresholds(connection, "P1") == (11.0, 11.0)
    assert _thresholds(connection, "P2") == (2.0, 2.0)


def test_config_change_requires_manual_dirty_before_recalculation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    connection = _connection(tmp_path)
    images_dir = tmp_path / "images"
    _insert_metadata(connection, "P1", is_used=1)
    image = np.arange(10_000, dtype=np.float32).reshape(100, 100)
    _write_image(images_dir, "P1", image)
    monkeypatch.setattr(config, "NORMALIZE_BORDER_MARGIN_PX", 0)
    monkeypatch.setattr(config, "NORMALIZE_PERCENTILES", (0.0, 100.0))
    assert normalize.run(images_dir=images_dir, connection=connection) == ("P1",)
    assert _thresholds(connection, "P1") == (0.0, 9999.0)

    monkeypatch.setattr(config, "NORMALIZE_PERCENTILES", (50.0, 50.0))
    assert normalize.run(images_dir=images_dir, connection=connection) == ()
    assert _thresholds(connection, "P1") == (0.0, 9999.0)

    pipeline.mark_dirty("normalize", "P1", connection=connection)
    assert normalize.run(images_dir=images_dir, connection=connection) == ("P1",)
    assert _thresholds(connection, "P1") == (4999.5, 4999.5)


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
        normalize.run(images_dir=images_dir, connection=connection)

    assert _thresholds(connection, "P1") is None
    assert not db.is_complete(connection, "normalize", "P1")
