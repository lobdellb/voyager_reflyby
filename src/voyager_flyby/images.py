"""Shared access to ingested image arrays."""

from __future__ import annotations

import pickle
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from voyager_flyby import config


def image_path(
    product_id: str,
    *,
    images_dir: Path = config.IMAGES_DIR,
) -> Path:
    return Path(images_dir) / f"{product_id}.pkl"


def load_image(
    product_id: str,
    *,
    images_dir: Path = config.IMAGES_DIR,
) -> NDArray[np.float32]:
    with image_path(product_id, images_dir=images_dir).open("rb") as handle:
        image = pickle.load(handle)  # noqa: S301 - pipeline-owned pickle
    if not isinstance(image, np.ndarray):
        raise TypeError(f"{product_id} pickle does not contain a NumPy array")
    return image
