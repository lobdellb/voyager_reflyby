"""Shared plumbing for the diagnostic Marimo notebooks (not a pipeline module)."""

import json
import pickle

import numpy as np
import plotly.express as px

from voyager_flyby import config, spice_geom

# Voyager 1's Saturn closest approach. Canonical value lives in config; kept as
# a re-export so notebooks can reach it without importing config directly.
CLOSEST_APPROACH = config.CLOSEST_APPROACH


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


RING_COLOURS = ((80, 160, 255), (80, 255, 160), (255, 220, 80))
LIMB_COLOUR = (255, 80, 80)


def limb_ellipse_points(
    col: float, row: float, eq_radius_px: float, polar_radius_px: float, pole_pa_deg: float, n=181
):
    """Points on the projected limb of the oblate planet, in (col, row) pixels.

    The short axis lies ALONG the projected spin axis (the planet is squashed
    pole-to-pole), the long axis perpendicular to it. `pole_pa_deg` is measured
    counter-clockwise from image-right with row increasing downward, so the pole
    direction in (col, row) is (cos, -sin).
    """
    theta = np.radians(pole_pa_deg)
    ux, uy = np.cos(theta), -np.sin(theta)  # along the pole
    t = np.linspace(0.0, 2.0 * np.pi, n)
    along_major = eq_radius_px * np.cos(t)
    along_minor = polar_radius_px * np.sin(t)
    cols = col + along_major * -uy + along_minor * ux
    rows = row + along_major * ux + along_minor * uy
    return list(zip(cols, rows, strict=True))


def render_overlay(row, size: int = 460, draw_caption: bool = True):
    """One frame with its SPICE-predicted limb ellipse and ring circles drawn on.

    Reads `cmatrix_json` / `state_json` straight from spice_geometry -- the first
    real consumer of the stored raw values, which confirms they are sufficient to
    reconstruct the geometry without touching kernels again.
    """
    from PIL import Image, ImageDraw

    image = load_image(row.product_id)
    im = Image.fromarray(rescale_for_display(image)).convert("RGB")
    draw = ImageDraw.Draw(im)

    cmat = np.array(json.loads(row.cmatrix_json)).reshape(3, 3)
    state = json.loads(row.state_json)
    pos = np.array(state["saturn_pos_km"])
    pole = np.array(state["saturn_pole_j2000"])
    scale = row.plate_scale_deg_px

    for radius_km, colour in zip(config.SPICE_RING_RADII_KM, RING_COLOURS, strict=True):
        pts = [
            spice_geom.project_to_pixel(cmat, p, scale)
            for p in spice_geom.ring_plane_points(pole, pos, radius_km, n=361)
        ]
        pts = [p for p in pts if p is not None]
        if len(pts) > 2:
            draw.line(pts + [pts[0]], fill=colour, width=2)

    a, b = row.saturn_eq_radius_px, row.saturn_polar_radius_px
    if np.isfinite(a) and np.isfinite(b) and a < 20000:
        draw.line(
            limb_ellipse_points(row.saturn_col, row.saturn_row, a, b, row.pole_pos_angle_deg),
            fill=LIMB_COLOUR,
            width=3,
        )

    if draw_caption:
        draw.text(
            (12, 12),
            f"{row.product_id}  {str(row.image_time)[:16]}  "
            f"{'NA' if 'NARROW' in row.instrument_name else 'WA'}  "
            f"d={row.distance_km / 1e6:.2f}e6km  dt={row.pointing_dt_s:.1f}s",
            fill=(255, 255, 0),
        )
    return np.asarray(im.resize((size, size)))
