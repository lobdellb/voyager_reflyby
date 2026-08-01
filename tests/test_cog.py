"""CoG analytic tests."""

import numpy as np

from voyager_flyby.stages.cog import compute_cog


def test_single_delta():
    img = np.zeros((100, 100), dtype=np.float32)
    # Compact bright blob (large enough to move 99th percentile above floor)
    img[5:95, 5:95] = 1.0
    img[28:33, 68:73] = 1000.0
    # Use full min/max so a compact peak dominates the mass after rescale
    result = compute_cog(img, percentiles=(0.0, 100.0), border=5)
    assert result["cog_row"] is not None
    assert abs(result["cog_row"] - 30) < 1.5
    assert abs(result["cog_col"] - 70) < 1.5


def test_uniform_box():
    img = np.zeros((200, 200), dtype=np.float32)
    img[50:150, 50:150] = 100.0
    result = compute_cog(img, border=5)
    assert abs(result["cog_row"] - 99.5) < 2.0
    assert abs(result["cog_col"] - 99.5) < 2.0
    assert result["cog_spread_px"] is not None
    assert result["cog_spread_px"] > 10


def test_zero_mass():
    img = np.zeros((50, 50), dtype=np.float32)
    result = compute_cog(img, border=5)
    assert result["cog_row"] is None
