"""Untracked export: PNG frames + ffmpeg video.

Not tracked in the DB, not resumable; overwrite-safe because every run writes
to a fresh output/export_{name}_{yyyyMMdd_hhmmss}/ directory.

Recipes differ in **one thing only** -- where the source frame is pasted on the
canvas. Selection, ordering, the camera-by-date filter, brightness rescaling,
annotation and encoding are all shared, which is what makes comparing two
recipes meaningful:

  basic            source-centered; every frame lands at the same coordinates.
  saturn_centered  pasted so the SPICE-predicted Saturn centre lands at the
                   canvas centre. Where that pushes the source off-canvas the
                   overlap is pasted and the rest clipped -- see paste_on_canvas.

`--compare` renders both over one identical frame list, loading each source
pickle once. `--limit` truncates the list for a quick look. Neither reshapes a
pipeline, so both are consistent with the "named recipes only" rule: adding a
new export *shape* still means adding a named recipe.

All filter_name values pass through untouched -- expect visible brightness
flicker, addressed in a later turn.
"""

import pickle
import sqlite3
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from voyager_flyby import config, scale_schedule
from voyager_flyby.stages.ingest import pickle_path

FONT_DIRS = [
    Path("/usr/share/fonts/truetype/dejavu"),
    Path("/usr/share/fonts/TTF"),
    Path("/usr/local/share/fonts"),
]

PROGRESS_EVERY = 200


def _load_font() -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(config.ANNOTATE_FONT_NAME, config.ANNOTATE_FONT_SIZE)
    except OSError:
        for d in FONT_DIRS:
            path = d / config.ANNOTATE_FONT_NAME
            if path.exists():
                return ImageFont.truetype(str(path), config.ANNOTATE_FONT_SIZE)
    raise RuntimeError(
        f"font {config.ANNOTATE_FONT_NAME!r} not found (looked in PIL's search path and "
        f"{[str(d) for d in FONT_DIRS]})"
    )


def select_camera(image_time: datetime, instrument_name: str) -> bool:
    """Which camera a frame must come from.

    Degraded-pointing windows win over the date rule: there the C-kernel record
    is unrelated to where the camera actually looked, and the wide-angle field
    covers 253% of the canvas against narrow angle's 34%, so Saturn stays whole
    rather than being truncated while it drifts (turn 6).
    """
    if scale_schedule.in_degraded_window(image_time):
        return instrument_name == config.DEGRADED_POINTING_CAMERA
    in_window = config.CAMERA_SWITCH_START <= image_time < config.CAMERA_SWITCH_END
    wanted = config.INSTRUMENT_WA if in_window else config.INSTRUMENT_NA
    return instrument_name == wanted


# --------------------------------------------------------------------------
# placement
# --------------------------------------------------------------------------


def rescale(image: np.ndarray, p01: float, p99: float) -> np.ndarray:
    """Percentile-rescale the source to uint8. Degenerate thresholds -> black."""
    if p99 > p01:
        v = np.clip((image - p01) / (p99 - p01), 0.0, 1.0) * 255
    else:
        v = np.zeros_like(image)
    return v.astype(np.uint8)


def paste_on_canvas(v: np.ndarray, offset: tuple[int, int]) -> np.ndarray:
    """Paste the source onto a black canvas at `offset` = (row, col), clipping.

    The offset is the canvas coordinate the source's (0, 0) lands on, and may be
    negative or beyond the canvas: `saturn_centered` legitimately produces large
    shifts near closest approach, where Saturn's centre can fall thousands of
    pixels outside the source frame. Whatever overlaps is pasted; the rest is
    clipped. A source entirely off-canvas yields a black frame rather than an
    error -- deliberate, so frame numbering stays gapless for ffmpeg.
    """
    canvas_size = config.EXPORT_CANVAS_SIZE
    canvas = np.zeros((canvas_size, canvas_size), dtype=np.uint8)
    src_h, src_w = v.shape
    r0, c0 = offset
    sr0, sc0 = max(0, -r0), max(0, -c0)  # first source row/col landing on canvas
    dr0, dc0 = max(0, r0), max(0, c0)  # where it lands
    h = min(src_h - sr0, canvas_size - dr0)
    w = min(src_w - sc0, canvas_size - dc0)
    if h > 0 and w > 0:
        canvas[dr0 : dr0 + h, dc0 : dc0 + w] = v[sr0 : sr0 + h, sc0 : sc0 + w]
    return canvas


def is_clipped(offset: tuple[int, int], src_shape=None) -> bool:
    """Whether any of the source falls outside the canvas at this offset."""
    src_h, src_w = src_shape or (config.EXPORT_SOURCE_SIZE, config.EXPORT_SOURCE_SIZE)
    r0, c0 = offset
    canvas_size = config.EXPORT_CANVAS_SIZE
    return r0 < 0 or c0 < 0 or r0 + src_h > canvas_size or c0 + src_w > canvas_size


def render_frame(image: np.ndarray, p01: float, p99: float) -> np.ndarray:
    """Rescale and paste source-centered -- the `basic` recipe's placement."""
    return paste_on_canvas(rescale(image, p01, p99), _offset_basic(None))


# --------------------------------------------------------------------------
# recipes: each supplies only a paste offset
# --------------------------------------------------------------------------


def _offset_basic(row) -> tuple[int, int]:
    offset = (config.EXPORT_CANVAS_SIZE - config.EXPORT_SOURCE_SIZE) // 2
    return offset, offset


def _offset_saturn_centered(row) -> tuple[int, int] | None:
    """Put the predicted Saturn centre at the canvas centre.

    Returns None when there is no usable geometry, which the caller turns into a
    source-centered fallback. With Saturn at the source centre this agrees with
    _offset_basic exactly.
    """
    keys = row.keys()
    if "saturn_col" not in keys or row["saturn_col"] is None or row["saturn_row"] is None:
        return None
    if "has_pointing" in keys and not row["has_pointing"]:
        return None
    half = config.EXPORT_CANVAS_SIZE / 2
    return int(round(half - row["saturn_row"])), int(round(half - row["saturn_col"]))


def _place_basic(row) -> tuple[float, tuple[int, int]]:
    return 1.0, _offset_basic(row)


def _place_saturn_centered(row) -> tuple[float, tuple[int, int]] | None:
    offset = _offset_saturn_centered(row)
    return None if offset is None else (1.0, offset)


def _place_saturn_centered_scaled(row) -> tuple[float, tuple[int, int]] | None:
    """Zoom and offset precomputed by the saturn_centered_scaled stage.

    The stored offset assumes the whole scaled source is pasted; the renderer
    crops for efficiency and recomputes the offset for the crop origin. They
    agree when the crop starts at (0, 0), and differ by zoom * crop_origin
    otherwise.
    """
    keys = row.keys()
    if "zoom" not in keys or row["zoom"] is None or row["paste_row"] is None:
        return None
    return float(row["zoom"]), (int(row["paste_row"]), int(row["paste_col"]))


# A recipe maps a frame row to (zoom, paste offset), or None to fall back to
# source-centered placement. Everything else about a render is shared.
RECIPES = {
    "basic": _place_basic,
    "saturn_centered": _place_saturn_centered,
    "saturn_centered_scaled": _place_saturn_centered_scaled,
}


def crop_resize(
    image: np.ndarray,
    zoom: float,
    center_row: float,
    center_col: float,
    canvas: int | None = None,
    filter_name: str | None = None,
) -> tuple[np.ndarray, tuple[int, int]]:
    """Resample the visible part of the source, returning it and its paste offset.

    Only canvas/zoom source pixels can ever appear, so at high zoom this touches
    a small fraction of the frame -- ~150x fewer pixels than resizing the whole
    source and cropping afterwards.

    The crop carries a filter margin (scale_schedule.crop_margin_px). That margin
    is *real image data*, not padding, and is deliberately not trimmed: pasted at
    the returned offset it falls outside the canvas, which is precisely how the
    resampling artifacts at the array edges are kept off-screen.

    Resampling happens in float32, before the percentile rescale, because
    resampling models a linear-radiance process while the rescale clips.
    """
    canvas = canvas if canvas is not None else config.EXPORT_CANVAS_SIZE
    filter_name = filter_name or config.SCALE_RESAMPLE_FILTER
    resample = getattr(Image.Resampling, filter_name)

    r_lo, r_hi, c_lo, c_hi = scale_schedule.crop_window(
        zoom, center_row, center_col, canvas, image.shape[0]
    )
    if r_hi <= r_lo or c_hi <= c_lo:
        return np.zeros((0, 0), dtype=np.float32), (0, 0)

    crop = np.ascontiguousarray(image[r_lo:r_hi, c_lo:c_hi], dtype=np.float32)
    out_h = max(1, int(round((r_hi - r_lo) * zoom)))
    out_w = max(1, int(round((c_hi - c_lo) * zoom)))
    resized = np.asarray(
        Image.fromarray(crop, mode="F").resize((out_w, out_h), resample), dtype=np.float32
    )
    half = canvas / 2.0
    offset = (
        int(round(half + (r_lo - center_row) * zoom)),
        int(round(half + (c_lo - center_col) * zoom)),
    )
    return resized, offset


def _annotate(img: Image.Image, font: ImageFont.FreeTypeFont, lines: list[str]) -> None:
    draw = ImageDraw.Draw(img)
    x, y = config.ANNOTATE_POS_XY
    for line in lines:
        draw.text((x, y), line, fill=config.ANNOTATE_COLOR, font=font)
        y += config.ANNOTATE_FONT_SIZE + 2


# --------------------------------------------------------------------------
# frame selection
# --------------------------------------------------------------------------


def select_frames(
    conn: sqlite3.Connection,
    limit: int | None = None,
    since: str | None = None,
    until: str | None = None,
) -> list[sqlite3.Row]:
    """The export frame list: used images, camera-filtered, time-ordered.

    Built once and shared by every recipe in a run -- a comparison is only
    honest if both videos cover exactly the same frames. The join to
    spice_geometry is a LEFT join (and is skipped entirely when the table does
    not exist) so a missing geometry row never silently drops a frame.
    """
    tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    joins, columns = "", ["product_id", "image_time", "instrument_name", "p01", "p99"]
    if "spice_geometry" in tables:
        joins += " LEFT JOIN spice_geometry USING (product_id)"
        columns += ["saturn_col", "saturn_row", "has_pointing"]
    if "saturn_centered_scaled" in tables:
        joins += " LEFT JOIN saturn_centered_scaled USING (product_id)"
        columns += ["zoom", "paste_row", "paste_col", "center_row", "center_col", "centering"]
    rows = conn.execute(
        f"""
        SELECT {", ".join(columns)}
        FROM image_metadata JOIN histogram_norm USING (product_id){joins}
        WHERE is_used = 1
        ORDER BY image_time ASC, product_id ASC
        """
    ).fetchall()
    if not rows:
        raise RuntimeError("nothing to export: no used images with histogram_norm rows")

    selected = []
    for row in rows:
        if row["image_time"] is None:
            raise RuntimeError(f"{row['product_id']}: is_used image has no image_time")
        if row["instrument_name"] not in (config.INSTRUMENT_NA, config.INSTRUMENT_WA):
            print(
                f"[export] WARNING: {row['product_id']} has unexpected instrument "
                f"{row['instrument_name']!r}; skipping"
            )
            continue
        if since and row["image_time"].strftime("%Y-%m-%d") < since:
            continue
        if until and row["image_time"].strftime("%Y-%m-%d") >= until:
            continue
        if select_camera(row["image_time"], row["instrument_name"]):
            selected.append(row)
    return selected[:limit] if limit else selected


def _dir_bytes(path: Path) -> int:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def ffmpeg_exe() -> str:
    """The ffmpeg binary: system PATH first, then a pip-provided static build.

    Frames are already on disk when this is called, so failing here should not
    look like the render failed -- hence the explicit message about both ways to
    supply ffmpeg and the note that the PNGs survive.
    """
    import shutil

    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        pass
    raise RuntimeError(
        "ffmpeg not found. Install it system-wide (`sudo apt install ffmpeg`) or add a "
        "bundled build (`uv add imageio-ffmpeg`). The rendered PNG frames are already "
        "written, so re-running the export is not necessary -- encode them directly."
    )


def run_export(
    name: str = "basic",
    annotate: bool = False,
    compare: bool = False,
    limit: int | None = None,
    since: str | None = None,
    until: str | None = None,
    conn: sqlite3.Connection | None = None,
    images_dir: Path | None = None,
    output_root: Path | None = None,
    run_ffmpeg: bool = True,
) -> Path:
    recipes = ["basic", "saturn_centered"] if compare else [name]
    for recipe in recipes:
        if recipe not in RECIPES:
            raise ValueError(f"unknown export recipe {recipe!r}; recipes are: {', '.join(RECIPES)}")
    from voyager_flyby import db  # local import: connect() creates cache dirs

    conn = conn if conn is not None else db.connect()
    images_dir = Path(images_dir) if images_dir else config.IMAGES_DIR
    output_root = Path(output_root) if output_root else config.REPO_ROOT / "output"

    stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    label = "compare" if compare else name
    out_dir = output_root / f"export_{label}_{stamp}"
    frame_dirs = {r: out_dir / (f"images_{r}" if compare else "images") for r in recipes}
    for d in frame_dirs.values():
        d.mkdir(parents=True)

    frames = select_frames(conn, limit=limit, since=since, until=until)
    if not frames:
        raise RuntimeError("no frames survived the camera-by-date filter")
    print(f"[export] {len(frames)} frames, recipes: {', '.join(recipes)}")

    font = _load_font() if annotate else None
    fallbacks = dict.fromkeys(recipes, 0)
    clipped = dict.fromkeys(recipes, 0)
    started = time.monotonic()

    for index, row in enumerate(frames):
        with open(pickle_path(images_dir, row["product_id"]), "rb") as f:
            image = pickle.load(f)
        # Unzoomed recipes share one rescale; zoomed ones resample first, since
        # resampling must happen in float before the percentile rescale clips.
        v_native = rescale(image, row["p01"], row["p99"])

        for recipe in recipes:
            placement = RECIPES[recipe](row)
            if placement is None:
                placement = (1.0, _offset_basic(row))
                fallbacks[recipe] += 1
            zoom, offset = placement

            if zoom == 1.0:
                v = v_native
            else:
                # Crop around the SAME point the placement centres on, which is
                # NOT always Saturn: inside a degraded-pointing window it is the
                # frame centre. Passing saturn_row/col here instead silently
                # ignores the centring mode -- it did exactly that once.
                scaled, offset = crop_resize(image, zoom, row["center_row"], row["center_col"])
                if scaled.size == 0:
                    v = np.zeros((1, 1), dtype=np.uint8)
                    offset = (-10, -10)  # entirely off-canvas -> black frame
                else:
                    v = rescale(scaled, row["p01"], row["p99"])

            if is_clipped(offset, v.shape):
                clipped[recipe] += 1
            img = Image.fromarray(paste_on_canvas(v, offset), mode="L")
            if annotate:
                # ANNOTATE_COLOR is not grey, so annotation forces RGB
                img = img.convert("RGB")
                utc_naive = row["image_time"].astimezone(UTC).replace(tzinfo=None)
                _annotate(
                    img,
                    font,
                    [
                        f"frame {index:05d}",
                        f"time  {utc_naive.isoformat()}Z",
                        f"pid   {row['product_id']}",
                    ],
                )
            img.save(frame_dirs[recipe] / f"image_{index:05d}.png")

        if (index + 1) % PROGRESS_EVERY == 0:
            elapsed = time.monotonic() - started
            rate = (index + 1) / elapsed
            eta = (len(frames) - index - 1) / rate
            print(f"[export] {index + 1}/{len(frames)}  {rate:.1f} frame/s  eta {eta / 60:.1f} min")

    elapsed = time.monotonic() - started
    print(
        f"[export] rendered {len(frames)} frames x {len(recipes)} recipe(s) in "
        f"{elapsed / 60:.1f} min ({len(frames) / elapsed:.1f} frame/s)"
    )
    for recipe in recipes:
        print(
            f"[export]   {recipe}: {fallbacks[recipe]} source-centered fallback(s), "
            f"{clipped[recipe]} frame(s) clipped at the canvas edge"
        )

    if run_ffmpeg:
        exe = ffmpeg_exe()
        for recipe in recipes:
            video = out_dir / (f"video_{recipe}.mp4" if compare else "video.mp4")
            cmd = [
                exe,
                "-y",
                "-framerate",
                str(config.EXPORT_FRAMERATE),
                "-i",
                str(frame_dirs[recipe] / "image_%05d.png"),
                *config.EXPORT_FFMPEG_ARGS,
                str(video),
            ]
            print(f"[export] {' '.join(cmd)}")
            subprocess.run(cmd, check=True)
            print(f"[export] wrote {video}")

    print(f"[export] {out_dir} is {_dir_bytes(out_dir) / 1e9:.2f} GB")
    return out_dir
