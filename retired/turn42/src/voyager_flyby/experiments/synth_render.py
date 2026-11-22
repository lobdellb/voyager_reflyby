"""A synthetic Saturn renderer, driven only by spice_geometry's raw columns
(turn 25, ray-traced turn 26) -- side by side with the real frame, across
the whole mission.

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

The disk is genuinely ray-traced (turn 26): every canvas pixel's camera ray
is intersected with Saturn's real oblate spheroid
(`spice_geom.ray_ellipsoid_intersection`), giving a true 3D hit point and
surface normal -- not a 2D ellipse-membership test. Shading is Lambertian
against the real sun direction (`state_json.sun_from_saturn_km`), which also
produces the terminator directly, with no separate approximation or
sphere/oblateness decoupling. A second ray from each lit surface point
toward the sun, tested against the ring plane, casts the rings' shadow on
the disk; the symmetric ray from each visible ring point toward the sun,
tested against the spheroid, casts the disk's shadow on the rings.

Known, deliberate simplifications, not oversights (KI-39):
  - Rings are two flat, infinitely-thin bands (`SYNTH_RING_BANDS`) with a
    real gap at the Cassini division -- not the ring system's fine
    structure (the actual C/B boundary, the F ring, etc).
  - No latitude-dependent cloud-band texture on the disk.
  - `SYNTH_DISK_BASE` and each band's albedo are untuned placeholders, not
    fit to any real photometry.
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
# shared: one camera-ray grid per frame, and the sun/pole/position it's
# tested against
# --------------------------------------------------------------------------


def camera_rays(row: dict, pane_px: int) -> np.ndarray:
    """Unit ray direction (reference frame) for every canvas pixel.

    Canvas is centred on (saturn_row, saturn_col) at zoom 1, no rotation --
    the same placement `render_real_pane` uses, so a canvas pixel means the
    same source-frame location in both panes. Computed once per frame and
    shared by the disk and ring code below, instead of each recomputing its
    own `unproject_pixel` grid.
    """
    rr, cc = np.mgrid[0:pane_px, 0:pane_px]
    src_col = cc - pane_px / 2.0 + row["saturn_col"]
    src_row = rr - pane_px / 2.0 + row["saturn_row"]
    cmat = np.array(json.loads(row["cmatrix_json"])).reshape(3, 3)
    return spice_geom.unproject_pixel(cmat, src_col, src_row, row["plate_scale_deg_px"])


def _geometry(row: dict):
    state = json.loads(row["state_json"])
    pos = np.array(state["saturn_pos_km"])
    pole = np.array(state["saturn_pole_j2000"])
    pole = pole / np.linalg.norm(pole)
    sun_dir = np.array(state["sun_from_saturn_km"])
    sun_dir = sun_dir / np.linalg.norm(sun_dir)
    return pos, pole, sun_dir


# --------------------------------------------------------------------------
# synthetic pane -- disk (ray-traced, turn 26)
# --------------------------------------------------------------------------


def disk_hit(row: dict, rays: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Disk mask, 3D hit points (reference frame), and surface normals --
    the near intersection of every camera ray with Saturn's oblate spheroid."""
    pos, pole, _ = _geometry(row)
    t, normal = spice_geom.ray_ellipsoid_intersection(
        rays, pos, pole, config.SATURN_EQ_RADIUS_KM, config.SATURN_POLAR_RADIUS_KM
    )
    disk_mask = np.isfinite(t)
    t_safe = np.where(disk_mask, t, 0.0)
    hit_points = rays * t_safe[..., None]  # ray origin is the spacecraft (0,0,0)
    return disk_mask, hit_points, normal


def ring_crossing_mask(
    origins: np.ndarray, ray_dir: np.ndarray, saturn_pos_km: np.ndarray, pole: np.ndarray
) -> np.ndarray:
    """Wherever a ray from `origins` toward `ray_dir` crosses the ring plane
    inside a real ring band (any interval in `config.SYNTH_RING_BANDS`),
    ignoring the Cassini-division gap between them -- shared by both shadow
    directions (rings on disk, disk on rings)."""
    pos = np.asarray(saturn_pos_km, dtype=float)
    dist = spice_geom.ring_plane_intersection_distance(ray_dir, pos, pole, ray_origin_ref=origins)
    dist_safe = np.where(np.isfinite(dist), dist, 0.0)
    crossing = origins + dist_safe[..., None] * np.asarray(ray_dir, dtype=float)
    radial = crossing - pos
    along_pole = np.tensordot(radial, pole, axes=([-1], [0]))[..., None] * pole
    radial_km = np.linalg.norm(radial - along_pole, axis=-1)
    in_any_band = np.zeros(radial_km.shape, dtype=bool)
    for inner, outer, _albedo in config.SYNTH_RING_BANDS:
        in_any_band |= (radial_km >= inner) & (radial_km <= outer)
    return np.isfinite(dist) & in_any_band


def disk_shading(
    row: dict, disk_mask: np.ndarray, hit_points: np.ndarray, normal: np.ndarray
) -> np.ndarray:
    """Lambertian shading against the real sun direction, darkened wherever
    the rings cast a shadow on the disk."""
    pos, pole, sun_dir = _geometry(row)
    lit = np.clip(np.tensordot(normal, sun_dir, axes=([-1], [0])), 0.0, None)
    shading = config.SYNTH_DISK_BASE * lit

    in_ring_shadow = ring_crossing_mask(hit_points, sun_dir, pos, pole)
    shading = np.where(in_ring_shadow, 0.0, shading)  # opaque shadow, v1 -- see KI-39
    return np.where(disk_mask, shading, 0.0)


# --------------------------------------------------------------------------
# synthetic pane -- rings: real bands with a Cassini-division gap,
# occlusion, and the disk's shadow
# --------------------------------------------------------------------------


def _to_canvas(col, row, center_col: float, center_row: float, pane_px: int):
    return col - center_col + pane_px / 2.0, row - center_row + pane_px / 2.0


def ring_band_masks(row: dict, pane_px: int) -> list[np.ndarray]:
    """One boolean washer-mask per `config.SYNTH_RING_BANDS` entry, in
    canvas coordinates -- exact projected points, not a fitted ellipse.
    Nothing is drawn for the Cassini-division gap between bands: that's the
    whole fix, there's no separate "gap" mask to build."""
    cmat = np.array(json.loads(row["cmatrix_json"])).reshape(3, 3)
    pos, pole, _ = _geometry(row)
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

    masks = []
    for inner_km, outer_km, _albedo in config.SYNTH_RING_BANDS:
        masks.append(contour_mask(outer_km) & ~contour_mask(inner_km))
    return masks


def ring_plane_hits(row: dict, rays: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Distance and 3D hit point (reference frame) where each camera ray
    crosses the ring plane -- shared by occlusion (disk hides the far ring)
    and the disk's shadow on the rings."""
    pos, pole, _ = _geometry(row)
    dist = spice_geom.ring_plane_intersection_distance(rays, pos, pole)
    dist_safe = np.where(np.isfinite(dist), dist, 0.0)
    hit_points = rays * dist_safe[..., None]
    return dist, hit_points


def ring_visible_mask(
    row: dict, washer_mask: np.ndarray, disk_mask: np.ndarray, ring_dist: np.ndarray
) -> np.ndarray:
    """`washer_mask`, minus the part hidden behind the disk -- resolved by
    the exact ray/ring-plane intersection distance already computed in
    `ring_plane_hits`, not a sampled approximation."""
    in_front = ring_dist < row["distance_km"]
    return washer_mask & (~disk_mask | in_front)


def ring_shadow_mask(row: dict, ring_hit_points: np.ndarray) -> np.ndarray:
    """Wherever the disk casts its shadow on the rings: a ray from each ring
    point toward the sun that hits Saturn's spheroid first is in shadow."""
    pos, pole, sun_dir = _geometry(row)
    t, _ = spice_geom.ray_ellipsoid_intersection(
        sun_dir,
        pos,
        pole,
        config.SATURN_EQ_RADIUS_KM,
        config.SATURN_POLAR_RADIUS_KM,
        ray_origin_ref=ring_hit_points,
    )
    return np.isfinite(t)


def ring_illumination_and_face(row: dict) -> tuple[float, float]:
    """(illumination, face): two frame-level brightness scalars for the
    rings (turn 28) -- neither varies per-pixel, since a flat ring's own
    normal doesn't vary across its face the way a sphere's does (there is
    no spatial gradient to compute), but overall brightness still should
    depend on illumination geometry, and currently didn't at all.

    illumination = |dot(pole, sun_dir)| = |sin(sun elevation above the ring
    plane)| -- a ring lit edge-on gets ~0 light per unit area, lit face-on
    gets the full amount, exactly the Lambertian physics the disk already
    uses, just without a spatial gradient.

    face = 1.0 if the camera is on the same side of the ring plane as the
    sun (the lit face), else SYNTH_RING_BACKLIT_FRACTION (the dark, backlit
    face) -- about half of turn 27's sweep is actually in this second case
    and was, before this turn, rendered identically to the first.
    """
    pos, pole, sun_dir = _geometry(row)
    camera_dir = -pos / np.linalg.norm(pos)
    illumination = abs(float(np.dot(pole, sun_dir)))
    same_side = np.sign(np.dot(pole, camera_dir)) == np.sign(np.dot(pole, sun_dir))
    face = 1.0 if same_side else config.SYNTH_RING_BACKLIT_FRACTION
    return illumination, face


def render_synthetic_pane(row: dict, pane_px: int) -> Image.Image:
    if row["saturn_row"] is None or row["state_json"] is None:
        return _blank_pane(pane_px, "no geometry")

    rays = camera_rays(row, pane_px)
    disk_mask, hit_points, normal = disk_hit(row, rays)
    canvas = disk_shading(row, disk_mask, hit_points, normal)

    ring_dist, ring_hit_points = ring_plane_hits(row, rays)
    shadowed = ring_shadow_mask(row, ring_hit_points)
    illumination, face = ring_illumination_and_face(row)
    for band_mask, (_inner, _outer, albedo) in zip(
        ring_band_masks(row, pane_px), config.SYNTH_RING_BANDS, strict=True
    ):
        visible = ring_visible_mask(row, band_mask, disk_mask, ring_dist)
        lit_value = config.SYNTH_DISK_BASE * albedo * illumination * face
        # Shadow (blocked from the sun entirely) and face/illumination (how
        # bright the unblocked light is) are independent and compose in
        # this order -- shadow always wins. Shadow itself is still
        # opaque/binary for v1: no partial attenuation, no penumbra. See
        # KI-39.
        canvas = np.where(visible & shadowed, 0.0, canvas)
        canvas = np.where(visible & ~shadowed, lit_value, canvas)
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
