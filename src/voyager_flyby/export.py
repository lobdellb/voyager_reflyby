"""Untracked "basic" export: PNG frames + ffmpeg video.

Not tracked in the DB, not resumable; overwrite-safe because every run
writes to a fresh output/export_{name}_{yyyyMMdd_hhmmss}/ directory.

Recipe "basic" (the only one): used images joined to their histogram_norm
thresholds, camera selected by date window (wide-angle near closest
approach, narrow-angle otherwise), source-centered on a black canvas.
Not CoG-centered in this turn; every frame lands at the same canvas
coordinates. All filter_name values pass through untouched — expect visible
brightness flicker, addressed in a later turn.

Named recipes only: new export shapes mean new named recipes, not flags.
"""

import pickle
import sqlite3
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from voyager_flyby import config
from voyager_flyby.stages.ingest import pickle_path

FONT_DIRS = [
    Path("/usr/share/fonts/truetype/dejavu"),
    Path("/usr/share/fonts/TTF"),
    Path("/usr/local/share/fonts"),
]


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
    """Camera-by-date filter: WA inside the closest-approach window, NA outside."""
    in_window = config.CAMERA_SWITCH_START <= image_time < config.CAMERA_SWITCH_END
    wanted = config.INSTRUMENT_WA if in_window else config.INSTRUMENT_NA
    return instrument_name == wanted


def render_frame(image: np.ndarray, p01: float, p99: float) -> np.ndarray:
    """Rescale by stored thresholds and paste source-centered on a black canvas."""
    if p99 > p01:
        v = np.clip((image - p01) / (p99 - p01), 0.0, 1.0) * 255
    else:
        v = np.zeros_like(image)
    v = v.astype(np.uint8)
    size, canvas_size = config.EXPORT_SOURCE_SIZE, config.EXPORT_CANVAS_SIZE
    canvas = np.zeros((canvas_size, canvas_size), dtype=np.uint8)
    offset = (canvas_size - size) // 2
    canvas[offset : offset + size, offset : offset + size] = v
    return canvas


def _annotate(img: Image.Image, font: ImageFont.FreeTypeFont, lines: list[str]) -> None:
    draw = ImageDraw.Draw(img)
    x, y = config.ANNOTATE_POS_XY
    for line in lines:
        draw.text((x, y), line, fill=config.ANNOTATE_COLOR, font=font)
        y += config.ANNOTATE_FONT_SIZE + 2


def run_export(
    name: str,
    annotate: bool = False,
    conn: sqlite3.Connection | None = None,
    images_dir: Path | None = None,
    output_root: Path | None = None,
    run_ffmpeg: bool = True,
) -> Path:
    if name != "basic":
        raise ValueError(f"unknown export recipe {name!r}; recipes are: basic")
    from voyager_flyby import db  # local import: connect() creates cache dirs

    conn = conn if conn is not None else db.connect()
    images_dir = Path(images_dir) if images_dir else config.IMAGES_DIR
    output_root = Path(output_root) if output_root else config.REPO_ROOT / "output"

    stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    out_dir = output_root / f"export_{name}_{stamp}"
    frames_dir = out_dir / "images"
    frames_dir.mkdir(parents=True)

    rows = conn.execute(
        """
        SELECT product_id, image_time, instrument_name, p01, p99
        FROM image_metadata JOIN histogram_norm USING (product_id)
        WHERE is_used = 1
        ORDER BY image_time ASC, product_id ASC
        """
    ).fetchall()
    if not rows:
        raise RuntimeError("nothing to export: no used images with histogram_norm rows")

    font = _load_font() if annotate else None
    frame_index = 0
    for row in rows:
        if row["image_time"] is None:
            raise RuntimeError(f"{row['product_id']}: is_used image has no image_time")
        if row["instrument_name"] not in (config.INSTRUMENT_NA, config.INSTRUMENT_WA):
            print(
                f"[export] WARNING: {row['product_id']} has unexpected instrument "
                f"{row['instrument_name']!r}; skipping"
            )
            continue
        if not select_camera(row["image_time"], row["instrument_name"]):
            continue
        with open(pickle_path(images_dir, row["product_id"]), "rb") as f:
            image = pickle.load(f)
        canvas = render_frame(image, row["p01"], row["p99"])
        img = Image.fromarray(canvas, mode="L").convert("RGB")
        if annotate:
            utc_naive = row["image_time"].astimezone(UTC).replace(tzinfo=None)
            _annotate(
                img,
                font,
                [
                    f"frame {frame_index:05d}",
                    f"time  {utc_naive.isoformat()}Z",
                    f"pid   {row['product_id']}",
                ],
            )
        img.save(frames_dir / f"image_{frame_index:05d}.png")
        frame_index += 1

    print(f"[export] wrote {frame_index} frames to {frames_dir}")
    if frame_index == 0:
        raise RuntimeError("no frames survived the camera-by-date filter")

    if run_ffmpeg:
        cmd = [
            "ffmpeg",
            "-y",
            "-framerate",
            str(config.EXPORT_FRAMERATE),
            "-i",
            str(frames_dir / "image_%05d.png"),
            *config.EXPORT_FFMPEG_ARGS,
            str(out_dir / "video.mp4"),
        ]
        print(f"[export] {' '.join(cmd)}")
        subprocess.run(cmd, check=True)
        print(f"[export] wrote {out_dir / 'video.mp4'}")
    return out_dir
