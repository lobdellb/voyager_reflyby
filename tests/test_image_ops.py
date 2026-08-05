"""Tests for shared image percentile and rescaling operations."""

from __future__ import annotations

import numpy as np
import pytest

from voyager_flyby.image_ops import (
    rescale_float,
    rescale_uint8,
    roi_percentiles,
)


def test_roi_percentiles_have_known_thresholds() -> None:
    image = np.arange(36, dtype=np.float32).reshape(6, 6)

    thresholds = roi_percentiles(image, percentiles=(25.0, 75.0), border_margin_px=1)

    assert thresholds == pytest.approx((12.25, 22.75))


def test_roi_percentiles_exclude_border_only_extremes() -> None:
    image = np.full((6, 6), 5.0, dtype=np.float32)
    image[0, :] = -1000.0
    image[-1, :] = 1000.0
    image[:, 0] = -1000.0
    image[:, -1] = 1000.0

    assert roi_percentiles(image, border_margin_px=1) == (5.0, 5.0)


def test_float_rescaling_clips_and_has_stable_dtype() -> None:
    image = np.array([[-5.0, 0.0, 5.0, 10.0, 15.0]], dtype=np.float64)

    scaled = rescale_float(image, 0.0, 10.0)

    np.testing.assert_array_equal(scaled, [[0.0, 0.0, 0.5, 1.0, 1.0]])
    assert scaled.dtype == np.float32
    assert scaled.flags.c_contiguous


def test_uint8_rescaling_uses_the_full_byte_range() -> None:
    scaled = rescale_uint8(np.array([0.0, 5.0, 10.0]), 0.0, 10.0)

    np.testing.assert_array_equal(scaled, [0, 127, 255])
    assert scaled.dtype == np.uint8


@pytest.mark.parametrize("thresholds", [(3.0, 3.0), (4.0, 3.0)])
def test_degenerate_ranges_produce_black_without_nans(
    thresholds: tuple[float, float],
) -> None:
    image = np.array([[3.0, np.nan], [np.inf, -np.inf]], dtype=np.float32)

    float_scaled = rescale_float(image, *thresholds)
    byte_scaled = rescale_uint8(image, *thresholds)

    np.testing.assert_array_equal(float_scaled, np.zeros((2, 2), dtype=np.float32))
    np.testing.assert_array_equal(byte_scaled, np.zeros((2, 2), dtype=np.uint8))
    assert np.isfinite(float_scaled).all()


def test_nonfinite_pixels_do_not_escape_rescaled_range() -> None:
    image = np.array([np.nan, -np.inf, np.inf], dtype=np.float32)

    np.testing.assert_array_equal(rescale_float(image, 0.0, 1.0), [0.0, 0.0, 1.0])


@pytest.mark.parametrize("margin", [-1, 2])
def test_roi_percentiles_reject_invalid_or_empty_margins(margin: int) -> None:
    with pytest.raises(ValueError, match="border"):
        roi_percentiles(np.zeros((4, 4)), border_margin_px=margin)
