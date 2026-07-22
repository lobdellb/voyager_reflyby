"""Shared image artifact and display helpers."""

from __future__ import annotations

import pickle
from pathlib import Path

import numpy as np

from voyager_flyby import config


def image_path(product_id: str) -> Path:
    return config.IMAGES_DIR / f"{product_id}.pkl"


def load(product_id: str) -> np.ndarray:
    with image_path(product_id).open("rb") as handle:
        image = pickle.load(handle)
    if not isinstance(image, np.ndarray):
        raise TypeError(f"{product_id}: pickle does not contain a numpy array")
    if image.shape != (config.EXPORT_SOURCE_SIZE, config.EXPORT_SOURCE_SIZE):
        raise ValueError(f"{product_id}: unexpected image shape {image.shape}")
    if image.dtype != np.float32:
        raise ValueError(f"{product_id}: unexpected image dtype {image.dtype}")
    return image


def percentile_roi(image: np.ndarray) -> np.ndarray:
    margin = config.NORMALIZE_BORDER_MARGIN_PX
    if margin < 0 or margin * 2 >= image.shape[0] or margin * 2 >= image.shape[1]:
        raise ValueError(f"invalid normalization border margin: {margin}")
    if margin == 0:
        return image
    return image[margin:-margin, margin:-margin]


def thresholds(image: np.ndarray) -> tuple[float, float]:
    values = np.percentile(percentile_roi(image), config.NORMALIZE_PERCENTILES)
    p01, p99 = float(values[0]), float(values[1])
    if not np.isfinite(p01) or not np.isfinite(p99):
        raise ValueError("normalization percentiles are not finite")
    return p01, p99


def rescale(image: np.ndarray, p01: float, p99: float) -> np.ndarray:
    if not np.isfinite(p01) or not np.isfinite(p99) or p99 <= p01:
        raise ValueError(f"invalid normalization thresholds: ({p01}, {p99})")
    return (np.clip((image - p01) / (p99 - p01), 0.0, 1.0) * 255).astype(np.uint8)
