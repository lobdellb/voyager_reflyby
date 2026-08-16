from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from tests.test_normalize import _insert_product, _write_image
from voyager_flyby.db import connect
from voyager_flyby.stages.cog import CogStage, calculate_cog


def test_single_delta_has_exact_centroid_and_zero_spread() -> None:
    image = np.zeros((7, 9), dtype=np.float32)
    image[2, 6] = 1

    result = calculate_cog(image, percentiles=(0, 100), border_margin_px=0)

    assert result == pytest.approx((2, 6, 0, 2))


def test_uniform_box_has_analytic_centroid_and_spread() -> None:
    image = np.zeros((8, 10), dtype=np.float32)
    image[2:4, 5:8] = 1

    row, col, spread, edge = calculate_cog(
        image,
        percentiles=(0, 100),
        border_margin_px=0,
    ) or (None, None, None, None)

    expected_spread = np.sqrt(0.25 + (2 / 3))
    assert (row, col) == pytest.approx((2.5, 6.0))
    assert spread == pytest.approx(expected_spread)
    assert edge == pytest.approx(2.5)


def test_off_center_gaussian_centroid() -> None:
    rows, cols = np.indices((101, 101))
    image = np.exp(-((rows - 30) ** 2 + (cols - 70) ** 2) / (2 * 5**2))

    row, col, _spread, _edge = calculate_cog(
        image,
        percentiles=(0, 100),
        border_margin_px=0,
    ) or (None, None, None, None)

    assert (row, col) == pytest.approx((30, 70), abs=0.05)


def test_flat_image_has_no_diagnostics() -> None:
    assert (
        calculate_cog(
            np.ones((10, 10)),
            percentiles=(0, 100),
            border_margin_px=0,
        )
        is None
    )


def test_cog_stage_writes_values_and_null_fallback(tmp_path: Path) -> None:
    images = tmp_path / "images"
    good = np.zeros((10, 10), dtype=np.float32)
    good[4, 7] = 1
    _write_image(images / "GOOD.pkl", good)
    (images / "BROKEN.pkl").parent.mkdir(parents=True, exist_ok=True)
    (images / "BROKEN.pkl").write_bytes(b"not a pickle")
    connection = connect(":memory:")
    _insert_product(connection, "GOOD", used=1)
    _insert_product(connection, "BROKEN", used=1)
    stage = CogStage(
        images_dir=images,
        percentiles=(0, 100),
        border_margin_px=0,
    )

    stage.run(connection)

    rows = {
        row["product_id"]: row for row in connection.execute("SELECT * FROM image_cog")
    }
    assert (rows["GOOD"]["cog_row"], rows["GOOD"]["cog_col"]) == (4, 7)
    assert rows["BROKEN"]["cog_row"] is None
    assert (
        connection.execute(
            "SELECT COUNT(*) FROM pipeline_state WHERE stage = 'cog'"
        ).fetchone()[0]
        == 2
    )
