from __future__ import annotations

import pickle
from pathlib import Path

import numpy as np
import pytest

from voyager_flyby import config
from voyager_flyby.db import connect
from voyager_flyby.pipeline import RunStats
from voyager_flyby.stages.ingest import ensure_schema
from voyager_flyby.stages.normalize import NormalizeStage, border_roi


def _write_image(path: Path, image: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as handle:
        pickle.dump(image.astype(np.float32), handle, protocol=5)


def _insert_product(connection, product_id: str, *, used: int) -> None:
    ensure_schema(connection)
    connection.execute(
        """
        INSERT INTO image_metadata (
            product_id, instrument_name, pvl_json,
            image_lines, image_line_samples, is_used
        )
        VALUES (?, ?, '{}', 1000, 1000, ?)
        """,
        (product_id, config.INSTRUMENT_NA, used),
    )
    connection.commit()


def test_normalize_computes_known_percentiles_and_skips_unused(
    tmp_path: Path,
) -> None:
    images = tmp_path / "images"
    used_image = np.arange(100, dtype=np.float32).reshape(10, 10)
    _write_image(images / "USED.pkl", used_image)
    _write_image(images / "UNUSED.pkl", used_image)
    connection = connect(":memory:")
    _insert_product(connection, "USED", used=1)
    _insert_product(connection, "UNUSED", used=0)
    stage = NormalizeStage(
        images_dir=images,
        percentiles=(25, 75),
        border_margin_px=1,
    )

    stats = stage.run(connection)

    row = connection.execute("SELECT * FROM histogram_norm").fetchone()
    expected = np.percentile(used_image[1:-1, 1:-1], (25, 75))
    assert stats == RunStats(processed=1, skipped=0)
    assert (row["p01"], row["p99"]) == pytest.approx(expected)
    assert row["product_id"] == "USED"


def test_normalize_retains_equal_flat_thresholds(tmp_path: Path) -> None:
    images = tmp_path / "images"
    _write_image(images / "FLAT.pkl", np.full((4, 4), 3, dtype=np.float32))
    connection = connect(":memory:")
    _insert_product(connection, "FLAT", used=1)

    NormalizeStage(
        images_dir=images,
        border_margin_px=0,
    ).run(connection)

    row = connection.execute("SELECT p01, p99 FROM histogram_norm").fetchone()
    assert (row["p01"], row["p99"]) == (3.0, 3.0)


def test_border_roi_rejects_invalid_margin() -> None:
    image = np.zeros((4, 4))

    with pytest.raises(ValueError, match="nonnegative"):
        border_roi(image, -1)
    with pytest.raises(ValueError, match="empty ROI"):
        border_roi(image, 2)
