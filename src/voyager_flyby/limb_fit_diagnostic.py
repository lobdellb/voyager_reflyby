"""One annotated PNG per `image_limb` row: predicted vs. fitted limb.

`turns/22/brief.md` -- the deliverable is images to look at, not a video and
not a pipeline change (`turns/22/plan.md` §3/§6). Renders the raw rescaled
**source** frame (not the export canvas: canvas placement depends on
`register`'s current, possibly-wrong correction, which is exactly what this
is meant to evaluate independently of) with the SPICE-predicted limb, the
fitted limb, and the individual edge detections drawn on top.

Detections and the fit are recomputed here rather than read back from
`image_limb`, which stores only the aggregate counts (`n_used`/`n_rejected`)
-- the per-point classification needed to draw green/red dots was never worth
a column of its own for a one-off diagnostic. Same inputs, same pure
function, so this reproduces exactly what the stage already measured.
"""

import pickle
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from voyager_flyby import config, limb_fit
from voyager_flyby.export import rescale
from voyager_flyby.stages.ingest import pickle_path

FONT_DIRS = [
    Path("/usr/share/fonts/truetype/dejavu"),
    Path("/usr/share/fonts/TTF"),
    Path("/usr/local/share/fonts"),
]

PREDICTED_COLOR = (0, 220, 220)  # cyan, dashed
FITTED_COLOR = (255, 60, 60)  # red, solid
USED_COLOR = (60, 255, 60)
REJECTED_COLOR = (255, 60, 60)
COG_COLOR = (255, 220, 0)
CAPTION_COLOR = (255, 255, 255)
CAPTION_BG = (0, 0, 0)

PROGRESS_EVERY = 200


def _load_font(size: int = config.ANNOTATE_FONT_SIZE) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(config.ANNOTATE_FONT_NAME, size)
    except OSError:
        for d in FONT_DIRS:
            path = d / config.ANNOTATE_FONT_NAME
            if path.exists():
                return ImageFont.truetype(str(path), size)
    return ImageFont.load_default()


def _draw_dashed_ellipse(draw: ImageDraw.ImageDraw, points_rc: np.ndarray, color, dash: int = 4):
    """`points_rc` is (n, 2) in (row, col); every other `dash`-point run is
    skipped so the predicted limb reads as dashed against the solid fit."""
    n = len(points_rc)
    for i in range(n):
        if (i // dash) % 2:
            continue
        p0 = points_rc[i]
        p1 = points_rc[(i + 1) % n]
        draw.line([(p0[1], p0[0]), (p1[1], p1[0])], fill=color, width=2)


def _draw_solid_ellipse(draw: ImageDraw.ImageDraw, points_rc: np.ndarray, color):
    xy = [(p[1], p[0]) for p in points_rc]
    xy.append(xy[0])
    draw.line(xy, fill=color, width=2)


def _cross(draw: ImageDraw.ImageDraw, row: float, col: float, color, r: int = 10):
    draw.line([(col - r, row), (col + r, row)], fill=color, width=2)
    draw.line([(col, row - r), (col, row + r)], fill=color, width=2)


def _x_mark(draw: ImageDraw.ImageDraw, row: float, col: float, color, r: int = 10):
    draw.line([(col - r, row - r), (col + r, row + r)], fill=color, width=2)
    draw.line([(col - r, row + r), (col + r, row - r)], fill=color, width=2)


def _dot(draw: ImageDraw.ImageDraw, row: float, col: float, color, r: int = 4):
    draw.ellipse([col - r, row - r, col + r, row + r], fill=color)


def render_one(image: np.ndarray, row, font: ImageFont.FreeTypeFont) -> Image.Image:
    """The annotated PNG for one `image_limb` row (joined with its geometry,
    histogram_norm, and cog columns)."""
    p01 = row["p01"] if row["p01"] is not None else float(image.min())
    p99 = row["p99"] if row["p99"] is not None else float(image.max())
    v = rescale(image, p01, p99)
    img = Image.fromarray(v, mode="L").convert("RGB")
    draw = ImageDraw.Draw(img)

    has_geometry = row["saturn_eq_radius_px"] is not None and row["predicted_row"] is not None
    result = None
    detections: list[limb_fit.Detection] = []
    if has_geometry:
        a, b, pole_pa = (
            row["saturn_eq_radius_px"],
            row["saturn_polar_radius_px"],
            row["pole_pos_angle_deg"],
        )
        predicted = limb_fit.predicted_boundary_points(
            row["predicted_row"], row["predicted_col"], a, b, pole_pa, 180
        )
        _draw_dashed_ellipse(draw, predicted, PREDICTED_COLOR)
        detections = limb_fit.detect_edge_points(
            image, row["predicted_row"], row["predicted_col"], a, b, pole_pa
        )
        result = limb_fit.fit_center(
            detections, row["predicted_row"], row["predicted_col"], a, b, pole_pa
        )
        used = set(id(d) for d in result.used_detections)
        for d in detections:
            _dot(draw, d.row, d.col, USED_COLOR if id(d) in used else REJECTED_COLOR)
        if row["status"] == "fit":
            fitted = limb_fit.predicted_boundary_points(
                row["fitted_row"], row["fitted_col"], a, b, pole_pa, 180
            )
            _draw_solid_ellipse(draw, fitted, FITTED_COLOR)
            _cross(draw, row["fitted_row"], row["fitted_col"], FITTED_COLOR)
        _x_mark(draw, row["predicted_row"], row["predicted_col"], PREDICTED_COLOR)

    if row["cog_row"] is not None:
        _dot(draw, row["cog_row"], row["cog_col"], COG_COLOR)

    def fmt(v, spec=".1f"):
        return "-" if v is None else format(v, spec)

    n_used = fmt(row["n_used"], "d") if row["n_used"] is not None else "-"
    n_rejected = fmt(row["n_rejected"], "d") if row["n_rejected"] is not None else "-"
    lines = [
        f"{row['product_id']}  {row['image_time']}",
        f"status={row['status']}  n_used={n_used}  n_rejected={n_rejected}",
        f"arc_coverage_deg={fmt(row['arc_coverage_deg'])}  residual_px={fmt(row['residual_px'])}",
        f"correction_px={fmt(row['correction_px'])}  "
        f"rotation_residual_deg={fmt(row['rotation_residual_deg'])}",
    ]
    line_h = font.size + 2
    widths = [draw.textlength(line, font=font) for line in lines]
    pad = 8
    draw.rectangle(
        (2, 2, 2 + max(widths) + 2 * pad, 2 + line_h * len(lines) + 2 * pad), fill=CAPTION_BG
    )
    x, y = 2 + pad, 2 + pad
    for line in lines:
        draw.text((x, y), line, fill=CAPTION_COLOR, font=font)
        y += line_h
    return img


def run(conn, images_dir: Path | None = None, output_root: Path | None = None) -> Path:
    """Render every `image_limb` row to `output/limb_fit_{timestamp}/images/`."""
    images_dir = Path(images_dir) if images_dir else config.IMAGES_DIR
    output_root = Path(output_root) if output_root else config.REPO_ROOT / "output"
    stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    out_dir = output_root / f"limb_fit_{stamp}" / "images"
    out_dir.mkdir(parents=True, exist_ok=True)

    rows = conn.execute(
        """
        SELECT l.*, m.image_time, h.p01, h.p99,
               s.saturn_eq_radius_px, s.saturn_polar_radius_px, s.pole_pos_angle_deg,
               c.cog_row, c.cog_col
        FROM image_limb l
        JOIN image_metadata m USING (product_id)
        LEFT JOIN histogram_norm h USING (product_id)
        LEFT JOIN spice_geometry s USING (product_id)
        LEFT JOIN image_cog c USING (product_id)
        ORDER BY m.image_time
        """
    ).fetchall()
    if not rows:
        raise RuntimeError("image_limb is empty: run `inv limb-fit` first")
    print(f"[limb_fit_diagnostic] rendering {len(rows)} image(s) to {out_dir}")

    font = _load_font()
    for i, row in enumerate(rows):
        with open(pickle_path(images_dir, row["product_id"]), "rb") as f:
            image = pickle.load(f)
        img = render_one(image, row, font)
        img.save(out_dir / f"image_{row['product_id']}.png")
        if (i + 1) % PROGRESS_EVERY == 0:
            print(f"[limb_fit_diagnostic] {i + 1}/{len(rows)}")
    print(f"[limb_fit_diagnostic] done: {len(rows)} image(s) in {out_dir}")
    return out_dir.parent
