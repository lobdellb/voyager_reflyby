"""Film-style brightness, dwell stills, and the three-colour overlay.

Brightness here is the film's: linear between each frame's stored p01 and p99, with no gamma
(the trial's renders add gamma 0.5). Geometry comes from the trial's `place`, which is tested
against `export.place_on_canvas`.
"""

from __future__ import annotations

import cv2
import numpy as np

from orb_trial import config as trial_config
from orb_trial import frames as fr
from orb_trial import step6_render as trial_render
from voyager_flyby import config as pipeline_config
from voyager_flyby import dwell, export, placement

# Light blue for the frame itself, red for the one before, green for the one after.
RED = np.array([0.0, 0.0, 1.0], dtype=np.float32)  # BGR
GREEN = np.array([0.0, 1.0, 0.0], dtype=np.float32)
LIGHT_BLUE = np.array([1.0, 0.75, 0.45], dtype=np.float32)


def load_norm() -> dict[str, tuple[float, float]]:
    conn = fr.connect_pipeline_readonly()
    out = {
        r["product_id"]: (r["p01"], r["p99"])
        for r in conn.execute("SELECT product_id, p01, p99 FROM histogram_norm")
    }
    conn.close()
    return out


def film_values(image: np.ndarray, p01: float, p99: float, gamma: float = 1.0) -> np.ndarray:
    """0..1 brightness as in the film, or with `gamma` for an overlay. -1 marks non-scene pixels."""
    scaled = np.clip((image - p01) / max(p99 - p01, 1e-6), 0.0, 1.0)
    if gamma != 1.0:
        scaled = scaled**gamma
    return np.where(fr.valid_mask(image), scaled, -1.0).astype(np.float32)


def pane_u8(values: np.ndarray, t: placement.Transform, pane: int) -> np.ndarray:
    return trial_render.to_u8(trial_render.place(values, t, pane))


def dwell_panes(pane: int) -> list[tuple[str, np.ndarray, int]]:
    """Each enabled dwell still as (product id, pane image, video frames held)."""
    out = []
    conn = fr.connect_pipeline_readonly()
    times = {
        r["product_id"]: r["image_time"]
        for r in conn.execute("SELECT product_id, image_time FROM image_metadata")
    }
    conn.close()
    entries = dwell.sort_chronologically(dwell.load_sequence(), times)
    for e in entries:
        canvas = export.render_dwell_canvas(fr.load_image(e.product_id), e.stretch, e.zoom)
        small = cv2.resize(canvas, (pane, pane), interpolation=cv2.INTER_AREA)
        out.append((e.product_id, small, e.frame_count(pipeline_config.EXPORT_FRAMERATE)))
    return out


def dwell_insert_position(frames: list[fr.Frame]) -> int:
    """The index of the first frame after the dwell section, as `export` splices it."""
    start = str(pipeline_config.DWELL_WINDOW_START)[:19]
    return sum(1 for f in frames if f.image_time[:19] <= start)


def overlay(
    previous: np.ndarray | None, current: np.ndarray, following: np.ndarray | None
) -> np.ndarray:
    """Three 0..1 panes added on one canvas: previous red, current light blue, following green.

    Non-scene pixels (below zero) add nothing.
    """
    h, w = current.shape
    out = np.zeros((h, w, 3), dtype=np.float32)
    for pane, colour in ((previous, RED), (current, LIGHT_BLUE), (following, GREEN)):
        if pane is None:
            continue
        out += np.maximum(pane, 0.0)[..., None] * colour
    return (np.clip(out, 0.0, 1.0) * 255.0).astype(np.uint8)


CANVAS = trial_config.CANVAS
