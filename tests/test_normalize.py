"""Normalize stage unit tests."""

import numpy as np

from voyager_flyby.stages.normalize import compute_percentiles


def test_known_percentiles():
    # Uniform image with known values
    img = np.zeros((100, 100), dtype=np.float32)
    img[:] = 50.0
    img[10:90, 10:90] = np.linspace(0, 100, 80 * 80, dtype=np.float32).reshape(80, 80)
    p01, p99 = compute_percentiles(img, percentiles=(0.0, 100.0), border=10)
    assert abs(p01 - 0.0) < 1e-3
    assert abs(p99 - 100.0) < 1e-3


def test_default_border_roi():
    img = np.full((1000, 1000), 10.0, dtype=np.float32)
    img[20:980, 20:980] = 200.0
    p01, p99 = compute_percentiles(img, percentiles=(1.0, 99.0), border=20)
    assert p01 > 100
    assert p99 > 100
