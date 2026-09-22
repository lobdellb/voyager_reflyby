"""A synthetic Saturn renderer, driven only by spice_geometry's raw columns
(turn 25) -- side by side with the real frame, across the whole mission.

Not a pipeline stage: no new table, no `pipeline.py` wiring, nothing feeding
back into `register`/`export`/`normalize`. Phase 1 of the analysis-by-
synthesis direction (this session's earlier discussion): build the model,
look at it against reality. Whether/how it gets used to match/correct
anything is a later turn's decision.

Both panes are placed identically: zoom 1, no canvas rotation, centred on
`saturn_row`/`saturn_col` straight from `spice_geometry` -- SPICE's raw,
uncorrected prediction, not `saturn_centered_scaled`/`register`'s corrected
center or `rotation_deg`'s KI-36 carry-forward override. This is the exact
regime the renderer will eventually need to search around, not something
already corrected by a different method.

Known, deliberate simplifications, not oversights (KI-39):
  - The terminator is built on a spherical proxy of radius `saturn_eq_radius_px`,
    then clipped to the true oblate disk mask -- not one 3D-consistent model.
  - No ring shadow on the disk, no disk shadow on the rings.
  - Rings are two flat, infinitely-thin bands from `SPICE_RING_RADII_KM`'s
    three boundary radii -- not the ring system's fine structure.
  - `SYNTH_LIMB_DARKENING`/`SYNTH_RING_ALBEDO` are untuned placeholders.
"""

from __future__ import annotations

import json
import pickle
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from voyager_flyby import config, export, spice_geom

GEOMETRY_COLUMNS = (
    "saturn_eq_radius_px",
    "saturn_polar_radius_px",
    "pole_pos_angle_deg",
    "phase_angle_deg",
    "sun_pos_angle_deg",
    "distance_km",
    "plate_scale_deg_px",
    "cmatrix_json",
    "state_json",
)


def candidate_frames(conn) -> list[dict]:
    """`export.select_frames()`'s own ordering/filtering, plus every
    `spice_geometry` column the renderer needs beyond what it already
    selects.

    Reuses `select_frames()` only for its (already correct, already tested)
    camera-by-date / dwell-window / EXPORT_EXCLUDED_FILTERS logic and frame
    order -- turn 25's brief, Q4, "match the real film exactly". Its own
    `saturn_row`/`saturn_col`/`has_pointing` are the raw SPICE prediction
    already (not register/schedule-corrected -- those live in separate
    columns `select_frames` also returns, which this module ignores), so
    only the extra geometry columns need a separate fetch.
    """
    base = export.select_frames(conn)
    pids = [r["product_id"] for r in base]
    geo: dict[str, object] = {}
    if pids:
        placeholders = ",".join("?" * len(pids))
        geo = {
            r["product_id"]: r
            for r in conn.execute(
                f"SELECT product_id, {', '.join(GEOMETRY_COLUMNS)} "
                f"FROM spice_geometry WHERE product_id IN ({placeholders})",
                pids,
            )
        }
    rows = []
    for r in base:
        merged = dict(r)
        extra = geo.get(r["product_id"])
        for col in GEOMETRY_COLUMNS:
            merged[col] = extra[col] if extra is not None else None
        rows.append(merged)
    return rows


def _blank_pane(pane_px: int, label: str) -> Image.Image:
    img = Image.new("RGB", (pane_px, pane_px), "#000")
    d = ImageDraw.Draw(img)
    d.text((6, pane_px // 2 - 6), label, fill="#f66")
    return img


# --------------------------------------------------------------------------
# real pane
# --------------------------------------------------------------------------


def render_real_pane(image: np.ndarray, row: dict, pane_px: int) -> Image.Image:
    """The real frame, placed at SPICE's raw prediction, zoom 1, no rotation."""
    if row["saturn_row"] is None or not row.get("has_pointing", True):
        return _blank_pane(pane_px, "no pointing")
    v = export.place_on_canvas(
        image,
        1.0,
        0.0,
        row["saturn_row"],
        row["saturn_col"],
        canvas=pane_px,
        fill=row["p01"] or 0.0,
    )
    return Image.fromarray(export.rescale(v, row["p01"], row["p99"]), "L").convert("RGB")


# --------------------------------------------------------------------------
# synthetic pane -- disk
# --------------------------------------------------------------------------


def disk_mask_and_shading(row: dict, pane_px: int) -> tuple[np.ndarray, np.ndarray]:
    """Boolean disk mask and its grayscale shading (limb darkening + terminator).

    Canvas is centred on (saturn_row, saturn_col) -- the same zoom=1,
    no-rotation placement `render_real_pane` uses, so a canvas pixel means
    the same source-frame location in both panes.
    """
    rr, cc = np.mgrid[0:pane_px, 0:pane_px].astype(np.float64)
    drow, dcol = rr - pane_px / 2.0, cc - pane_px / 2.0

    theta_p = np.radians(row["pole_pos_angle_deg"])
    ux, uy = np.cos(theta_p), -np.sin(theta_p)  # "along the pole" -- same convention
    a = row["saturn_eq_radius_px"]  # as analysis.notebook_helpers.limb_ellipse_points
    b = row["saturn_polar_radius_px"]
    # (ux, uy) rotated 90 degrees gives the major-axis direction; the inverse
    # of limb_ellipse_points' forward map (col,row) = major*(-uy,ux) + minor*(ux,uy)
    # is its own transpose (that 2x2 map is an involution -- M @ M == I),
    # verified by test_disk_mask_matches_limb_ellipse_points_boundary.
    along_major = -uy * dcol + ux * drow
    along_minor = ux * dcol + uy * drow
    disk_mask = (along_major / a) ** 2 + (along_minor / b) ** 2 <= 1.0

    theta_s = np.radians(row["sun_pos_angle_deg"])
    R = a  # oblateness and the terminator are deliberately decoupled for v1 (KI-39):
    # the terminator is built on a spherical proxy of radius R, then clipped
    # to the true oblate disk_mask -- not a fully 3D-consistent single model.
    u = (dcol * np.cos(theta_s) - drow * np.sin(theta_s)) / R
    v = (dcol * np.sin(theta_s) + drow * np.cos(theta_s)) / R
    phase = np.radians(row["phase_angle_deg"])
    w = np.sqrt(np.clip(1.0 - u**2 - v**2, 0.0, None))
    lit = u * np.sin(phase) + w * np.cos(phase) >= 0.0

    mu = np.sqrt(np.clip(1.0 - (along_major / a) ** 2 - (along_minor / b) ** 2, 0.0, None))
    shading = np.where(
        lit,
        config.SYNTH_DISK_BASE * (1.0 - config.SYNTH_LIMB_DARKENING * (1.0 - mu)),
        0.0,
    )
    return disk_mask, shading


# --------------------------------------------------------------------------
# synthetic pane -- rings
# --------------------------------------------------------------------------


def _to_canvas(col, row, center_col: float, center_row: float, pane_px: int):
    return col - center_col + pane_px / 2.0, row - center_row + pane_px / 2.0


def ring_band_masks(row: dict, pane_px: int) -> list[np.ndarray]:
    """One boolean washer-mask per (inner, outer) pair of `SPICE_RING_RADII_KM`,
    in canvas coordinates -- exact projected points, not a fitted ellipse."""
    cmat = np.array(json.loads(row["cmatrix_json"])).reshape(3, 3)
    state = json.loads(row["state_json"])
    pos, pole = np.array(state["saturn_pos_km"]), np.array(state["saturn_pole_j2000"])
    scale = row["plate_scale_deg_px"]

    def contour_mask(radius_km):
        pts3d = spice_geom.ring_plane_points(pole, pos, radius_km, n=361)
        canvas_pts = []
        for p in pts3d:
            projected = spice_geom.project_to_pixel(cmat, p, scale)
            if projected is None:
                continue
            col, r = projected
            cc, rr = _to_canvas(col, r, row["saturn_col"], row["saturn_row"], pane_px)
            canvas_pts.append((cc, rr))
        m = Image.new("1", (pane_px, pane_px), 0)
        if len(canvas_pts) > 2:
            ImageDraw.Draw(m).polygon(canvas_pts, fill=1)
        return np.asarray(m, dtype=bool)

    radii = config.SPICE_RING_RADII_KM
    contours = [contour_mask(r) for r in radii]
    return [outer & ~inner for inner, outer in zip(contours[:-1], contours[1:], strict=True)]


def ring_visible_mask(
    row: dict, pane_px: int, washer_mask: np.ndarray, disk_mask: np.ndarray
) -> np.ndarray:
    """`washer_mask`, minus the part hidden behind the disk -- resolved by an
    exact ray/ring-plane intersection per canvas pixel, not a sampled
    approximation."""
    rr, cc = np.mgrid[0:pane_px, 0:pane_px]
    src_col = cc - pane_px / 2.0 + row["saturn_col"]
    src_row = rr - pane_px / 2.0 + row["saturn_row"]
    cmat = np.array(json.loads(row["cmatrix_json"])).reshape(3, 3)
    ray = spice_geom.unproject_pixel(cmat, src_col, src_row, row["plate_scale_deg_px"])
    state = json.loads(row["state_json"])
    dist = spice_geom.ring_plane_intersection_distance(
        ray, np.array(state["saturn_pos_km"]), np.array(state["saturn_pole_j2000"])
    )
    in_front = dist < row["distance_km"]
    return washer_mask & (~disk_mask | in_front)


def render_synthetic_pane(row: dict, pane_px: int) -> Image.Image:
    if row["saturn_row"] is None or row["saturn_eq_radius_px"] is None:
        return _blank_pane(pane_px, "no geometry")
    disk_mask, shading = disk_mask_and_shading(row, pane_px)
    canvas = np.zeros((pane_px, pane_px), dtype=np.float64)
    canvas[disk_mask] = shading[disk_mask]
    for band_mask, albedo in zip(
        ring_band_masks(row, pane_px), config.SYNTH_RING_ALBEDO, strict=True
    ):
        visible = ring_visible_mask(row, pane_px, band_mask, disk_mask)
        canvas[visible] = config.SYNTH_DISK_BASE * albedo
    return Image.fromarray(np.clip(canvas, 0, 255).astype(np.uint8), "L").convert("RGB")


# --------------------------------------------------------------------------
# composition and orchestration
# --------------------------------------------------------------------------


def compose_side_by_side(
    real: Image.Image, synth: Image.Image, pane_px: int, caption: str
) -> Image.Image:
    """Two panes, real | synthetic, one caption bar."""
    caption_px = 24
    sheet = Image.new("RGB", (pane_px * 2, pane_px + caption_px), "#181818")
    sheet.paste(real, (0, 0))
    sheet.paste(synth, (pane_px, 0))
    d = ImageDraw.Draw(sheet)
    d.text((6, pane_px + 4), f"real  |  synthetic      {caption}", fill="#ffe")
    return sheet


def run(
    conn,
    out_dir: Path,
    pane_px: int | None = None,
    limit: int | None = None,
    step: int | None = None,
) -> Path:
    pane_px = pane_px if pane_px is not None else config.SYNTH_PANE_PX
    step = step if step else 1

    rows = candidate_frames(conn)[::step]
    if limit:
        rows = rows[:limit]
    if not rows:
        raise RuntimeError("synth-compare: no frames selected")

    images_dir = out_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)

    for n, row in enumerate(rows, 1):
        pkl = config.IMAGES_DIR / f"{row['product_id']}.pkl"
        image = pickle.loads(pkl.read_bytes()).astype(np.float32)
        real = render_real_pane(image, row, pane_px)
        synth = render_synthetic_pane(row, pane_px)
        caption = f"{row['product_id']}  {str(row['image_time'])[:16]}"
        sheet = compose_side_by_side(real, synth, pane_px, caption)
        sheet.save(images_dir / f"frame_{n:05d}.png")
        if n % 100 == 0 or n == len(rows):
            print(f"[synth-compare] {n}/{len(rows)}")

    exe = export.ffmpeg_exe()
    video = out_dir / "video.mp4"
    cmd = [
        exe,
        "-y",
        "-framerate",
        str(config.SYNTH_FRAMERATE),
        "-i",
        str(images_dir / "frame_%05d.png"),
        *config.EXPORT_FFMPEG_ARGS,
        str(video),
    ]
    print(f"[synth-compare] {' '.join(cmd)}")
    subprocess.run(cmd, check=True)
    print(f"[synth-compare] {len(rows)} frames -> {video}")
    return out_dir
