"""Untracked export: basic recipe (source-centered canvas + optional video)."""

from __future__ import annotations

import logging
import sqlite3
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from voyager_flyby import config, db

logger = logging.getLogger(__name__)


def select_basic_rows(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Query used images with histogram_norm, apply camera-by-date, order."""
    rows = conn.execute(
        """
        SELECT m.product_id, m.image_time, m.instrument_name, h.p01, h.p99
        FROM image_metadata AS m
        JOIN histogram_norm AS h USING (product_id)
        WHERE m.is_used = 1
        ORDER BY m.image_time ASC, m.product_id ASC
        """
    ).fetchall()

    selected: list[sqlite3.Row] = []
    for row in rows:
        inst = row["instrument_name"]
        t: datetime = row["image_time"]
        if t.tzinfo is None:
            t = t.replace(tzinfo=UTC)
        in_window = config.CAMERA_SWITCH_START <= t < config.CAMERA_SWITCH_END
        if in_window:
            want = config.INSTRUMENT_WA
        else:
            want = config.INSTRUMENT_NA
        if inst == want:
            selected.append(row)
        elif inst not in (config.INSTRUMENT_NA, config.INSTRUMENT_WA):
            logger.warning("skip unknown instrument %s for %s", inst, row["product_id"])
        # else: wrong camera for this date — drop silently
    return selected


def rescale_to_uint8(image: np.ndarray, p01: float, p99: float) -> np.ndarray:
    denom = p99 - p01
    if denom == 0:
        v = np.zeros_like(image, dtype=np.float32)
    else:
        v = np.clip((image - p01) / denom, 0.0, 1.0)
    return (v * 255.0).astype(np.uint8)


def paste_source_centered(
    source_u8: np.ndarray,
    *,
    canvas_size: int = config.EXPORT_CANVAS_SIZE,
    source_size: int = config.EXPORT_SOURCE_SIZE,
) -> np.ndarray:
    canvas = np.zeros((canvas_size, canvas_size), dtype=np.uint8)
    off = (canvas_size - source_size) // 2
    canvas[off : off + source_size, off : off + source_size] = source_u8
    return canvas


def resolve_font(
    name: str = config.ANNOTATE_FONT_NAME,
    size: int = config.ANNOTATE_FONT_SIZE,
) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    for directory in config.ANNOTATE_FONT_SEARCH_PATHS:
        candidate = directory / name
        if candidate.is_file():
            return ImageFont.truetype(str(candidate), size=size)
    logger.warning("font %s not found; using Pillow default", name)
    return ImageFont.load_default()


def annotate_frame(
    canvas_u8: np.ndarray,
    *,
    frame_index: int,
    image_time: datetime,
    product_id: str,
) -> Image.Image:
    rgb = np.stack([canvas_u8, canvas_u8, canvas_u8], axis=-1)
    img = Image.fromarray(rgb, mode="RGB")
    draw = ImageDraw.Draw(img)
    font = resolve_font()
    if image_time.tzinfo is None:
        image_time = image_time.replace(tzinfo=UTC)
    iso = image_time.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S")
    lines = [
        f"frame {frame_index:05d}",
        f"time  {iso}Z",
        f"pid   {product_id}",
    ]
    x, y = config.ANNOTATE_POS_XY
    draw.multiline_text(
        (x, y),
        "\n".join(lines),
        fill=config.ANNOTATE_COLOR,
        font=font,
        spacing=2,
    )
    return img


def canvas_to_image(canvas_u8: np.ndarray) -> Image.Image:
    rgb = np.stack([canvas_u8, canvas_u8, canvas_u8], axis=-1)
    return Image.fromarray(rgb, mode="RGB")


def export_basic(
    conn: sqlite3.Connection,
    *,
    name: str = "basic",
    annotate: bool = False,
    images_dir: Path | None = None,
    output_root: Path | None = None,
    write_video: bool = True,
    now: datetime | None = None,
) -> Path:
    """Run the basic export recipe. Returns the run output directory."""
    if name != "basic":
        raise ValueError(f"unknown export recipe: {name}")

    img_dir = Path(images_dir) if images_dir else config.IMAGES_DIR
    root = Path(output_root) if output_root else config.OUTPUT_DIR
    stamp = (now or datetime.now(UTC)).strftime("%Y%m%d_%H%M%S")
    out_dir = root / f"export_{name}_{stamp}"
    frames_dir = out_dir / "images"
    frames_dir.mkdir(parents=True, exist_ok=True)

    rows = select_basic_rows(conn)
    logger.info("export basic: %d frames", len(rows))

    for i, row in enumerate(rows):
        image = db.load_image_pickle(row["product_id"], images_dir=img_dir)
        u8 = rescale_to_uint8(image, row["p01"], row["p99"])
        canvas = paste_source_centered(u8)
        if annotate:
            pil = annotate_frame(
                canvas,
                frame_index=i,
                image_time=row["image_time"],
                product_id=row["product_id"],
            )
        else:
            pil = canvas_to_image(canvas)
        pil.save(frames_dir / f"image_{i:05d}.png")

    if write_video and rows:
        video_path = out_dir / "video.mp4"
        cmd = [
            "ffmpeg",
            "-y",
            "-framerate",
            str(config.EXPORT_FRAMERATE),
            "-i",
            str(frames_dir / "image_%05d.png"),
            *config.EXPORT_FFMPEG_ARGS,
            str(video_path),
        ]
        logger.info("running %s", " ".join(cmd))
        subprocess.run(cmd, check=True)
    elif write_video and not rows:
        logger.warning("no frames to stitch")

    return out_dir
