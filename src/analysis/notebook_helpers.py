"""Shared plumbing for the diagnostic Marimo notebooks (not a pipeline module)."""

import pickle
from datetime import UTC, datetime

import numpy as np
import plotly.express as px

from voyager_flyby import config

# Voyager 1's Saturn closest approach (for "near closest approach" panels)
CLOSEST_APPROACH = datetime(1980, 11, 12, 23, 46, tzinfo=UTC)


def load_image(product_id: str) -> np.ndarray:
    with open(config.IMAGES_DIR / f"{product_id}.pkl", "rb") as f:
        return pickle.load(f)


def rescale_for_display(
    image: np.ndarray, p01: float | None = None, p99: float | None = None
) -> np.ndarray:
    """Percentile rescale to uint8 (computes 1/99 percentiles when not given)."""
    if p01 is None or p99 is None:
        p01, p99 = np.percentile(image, (1.0, 99.0))
    if p99 <= p01:
        return np.zeros_like(image, dtype=np.uint8)
    return (np.clip((image - p01) / (p99 - p01), 0.0, 1.0) * 255).astype(np.uint8)


def thumbnail_grid(
    product_ids: list[str],
    captions: list[str] | None = None,
    n_cols: int = 4,
    downsample: int = 4,
    thresholds: dict[str, tuple[float, float]] | None = None,
):
    """One plotly figure: a tiled grid of rescaled thumbnails with corner captions."""
    captions = captions if captions is not None else product_ids
    tile = config.EXPORT_SOURCE_SIZE // downsample
    n_rows = (len(product_ids) + n_cols - 1) // n_cols
    grid = np.zeros((n_rows * tile, n_cols * tile), dtype=np.uint8)
    for i, pid in enumerate(product_ids):
        image = load_image(pid)
        p01, p99 = (thresholds or {}).get(pid, (None, None))
        thumb = rescale_for_display(image, p01, p99)[::downsample, ::downsample]
        r, c = divmod(i, n_cols)
        grid[r * tile : (r + 1) * tile, c * tile : (c + 1) * tile] = thumb
    fig = px.imshow(grid, color_continuous_scale="gray", zmin=0, zmax=255)
    for i, caption in enumerate(captions):
        r, c = divmod(i, n_cols)
        fig.add_annotation(
            x=c * tile + 4,
            y=r * tile + 12,
            text=str(caption),
            showarrow=False,
            font={"color": "yellow", "size": 10},
            xanchor="left",
        )
    fig.update_layout(coloraxis_showscale=False, height=250 * n_rows, width=250 * n_cols)
    fig.update_xaxes(showticklabels=False)
    fig.update_yaxes(showticklabels=False)
    return fig
