from __future__ import annotations

import pickle
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest

from tests.conftest import insert_metadata
from voyager_flyby import config
from voyager_flyby.db import connect
from voyager_flyby.stages import cog, normalize


def test_thresholds_and_rescale(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "NORMALIZE_BORDER_MARGIN_PX", 1)
    monkeypatch.setattr(config, "NORMALIZE_PERCENTILES", (0.0, 100.0))
    image = np.arange(36, dtype=np.float32).reshape(6, 6)
    low, high = normalize.thresholds(image)
    assert (low, high) == (7.0, 28.0)
    scaled = normalize.rescale_uint8(image, low, high)
    assert scaled.dtype == np.uint8
    assert scaled[0, 0] == 0
    assert scaled[-1, -1] == 255
    assert not normalize.rescale_uint8(image, 1, 1).any()


def test_cog_known_centroids(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cog, "local_thresholds", lambda image: (0.0, 1.0))
    delta = np.zeros((11, 11), dtype=np.float32)
    delta[3, 7] = 1
    assert cog.calculate(delta) == (3.0, 7.0, 0.0, 3.0)

    box = np.zeros((11, 11), dtype=np.float32)
    box[2:5, 6:9] = 1
    row, col, spread, edge = cog.calculate(box)
    assert row == pytest.approx(3)
    assert col == pytest.approx(7)
    assert spread == pytest.approx((4 / 3) ** 0.5)
    assert edge == pytest.approx(3)


def test_cog_off_center_gaussian(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cog, "local_thresholds", lambda image: (0.0, 1.0))
    rows, cols = np.indices((101, 101))
    image = np.exp(-((rows - 30) ** 2 + (cols - 70) ** 2) / (2 * 5**2)).astype(
        np.float32
    )
    row, col, spread, edge = cog.calculate(image)
    assert row == pytest.approx(30, abs=0.01)
    assert col == pytest.approx(70, abs=0.01)
    assert spread == pytest.approx(5 * 2**0.5, rel=0.01)
    assert edge == pytest.approx(30, abs=0.01)


def test_zero_mass_has_no_cog(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cog, "local_thresholds", lambda image: (0.0, 1.0))
    assert cog.calculate(np.zeros((10, 10), dtype=np.float32)) is None


def test_normalize_and_cog_stage_resume(isolated_paths: Path) -> None:
    connection = connect()
    insert_metadata(
        connection,
        "FRAME",
        image_time=datetime(1980, 11, 1, tzinfo=UTC),
        used=1,
    )
    connection.close()
    image = np.zeros((1000, 1000), dtype=np.float32)
    image[400:600, 400:600] = 100
    image_path = Path(config.IMAGES_DIR) / "FRAME.pkl"
    image_path.parent.mkdir(parents=True)
    with image_path.open("wb") as stream:
        pickle.dump(image, stream, protocol=5)

    assert normalize.run() == 1
    assert normalize.run() == 0
    assert cog.run() == 1
    assert cog.run() == 0
    connection = connect()
    norm = connection.execute("SELECT * FROM histogram_norm").fetchone()
    center = connection.execute("SELECT * FROM image_cog").fetchone()
    assert norm["p01"] == 0
    assert norm["p99"] == 100
    assert center["cog_row"] == pytest.approx(499.5)
    assert center["cog_col"] == pytest.approx(499.5)


def test_cog_load_failure_records_null(isolated_paths: Path) -> None:
    connection = connect()
    insert_metadata(connection, "MISSING", used=1)
    connection.close()
    assert cog.run() == 1
    connection = connect()
    row = connection.execute("SELECT * FROM image_cog").fetchone()
    assert row["cog_row"] is None
