"""Shared image percentile and rescaling operations."""

from __future__ import annotations

import math

import numpy as np
from numpy.typing import ArrayLike, NDArray

from voyager_flyby import config


def roi_percentiles(
    image: ArrayLike,
    *,
    percentiles: tuple[float, float] | None = None,
    border_margin_px: int | None = None,
) -> tuple[float, float]:
    """Measure two percentiles after excluding an equal border on every side."""
    array = np.asarray(image)
    if array.ndim != 2:
        raise ValueError("image must be a two-dimensional array")

    selected_percentiles = (
        config.NORMALIZE_PERCENTILES if percentiles is None else percentiles
    )
    if (
        len(selected_percentiles) != 2
        or not 0 <= selected_percentiles[0] < selected_percentiles[1] <= 100
    ):
        raise ValueError("percentiles must satisfy 0 <= low < high <= 100")

    margin = (
        config.NORMALIZE_BORDER_MARGIN_PX
        if border_margin_px is None
        else border_margin_px
    )
    if type(margin) is not int or margin < 0:
        raise ValueError("border_margin_px must be a non-negative integer")
    if any(2 * margin >= size for size in array.shape):
        raise ValueError("border margin leaves an empty image ROI")

    roi = array if margin == 0 else array[margin:-margin, margin:-margin]
    low, high = np.percentile(roi, selected_percentiles)
    return float(low), float(high)


def rescale_float(image: ArrayLike, p01: float, p99: float) -> NDArray[np.float32]:
    """Clip an image to ``[p01, p99]`` and rescale it to float32 ``[0, 1]``.

    A non-finite or non-positive threshold range has no usable brightness
    information and deterministically produces a black image.
    """
    array = np.asarray(image)
    if not math.isfinite(p01) or not math.isfinite(p99) or p99 <= p01:
        return np.zeros(array.shape, dtype=np.float32)

    scaled = (array.astype(np.float32, copy=False) - p01) / (p99 - p01)
    scaled = np.nan_to_num(scaled, nan=0.0, posinf=1.0, neginf=0.0)
    np.clip(scaled, 0.0, 1.0, out=scaled)
    return np.ascontiguousarray(scaled, dtype=np.float32)


def rescale_uint8(image: ArrayLike, p01: float, p99: float) -> NDArray[np.uint8]:
    """Return the shared rescaling result encoded from black 0 to white 255."""
    scaled = rescale_float(image, p01, p99)
    return np.ascontiguousarray((scaled * 255.0).astype(np.uint8))
