"""Fixed-recipe image and video export."""

from __future__ import annotations

import logging
import pickle
import sqlite3
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from voyager_flyby import config, db
from voyager_flyby.stages import ingest, normalize

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class ExportFrame:
    product_id: str
    image_time: datetime
    instrument_name: str
    p01: float
    p99: float


def select_frames(connection: sqlite3.Connection) -> list[ExportFrame]:
    """Select, camera-filter, and totally order frames for the basic recipe."""
    rows = connection.execute(
        """
        SELECT product_id, image_time, instrument_name, p01, p99
        FROM image_metadata
        JOIN histogram_norm USING (product_id)
        WHERE is_used = 1
        ORDER BY image_time ASC, product_id ASC
        """
    )
    selected: list[ExportFrame] = []
    for row in rows:
        timestamp = row["image_time"]
        instrument = row["instrument_name"]
        inside_switch = (
            config.CAMERA_SWITCH_START <= timestamp < config.CAMERA_SWITCH_END
        )
        expected = config.INSTRUMENT_WA if inside_switch else config.INSTRUMENT_NA
        if instrument not in {config.INSTRUMENT_NA, config.INSTRUMENT_WA}:
            LOGGER.warning(
                "skipping %s with unknown instrument %r",
                row["product_id"],
                instrument,
            )
            continue
        if instrument != expected:
            continue
        selected.append(
            ExportFrame(
                product_id=row["product_id"],
                image_time=timestamp,
                instrument_name=instrument,
                p01=float(row["p01"]),
                p99=float(row["p99"]),
            )
        )
    return selected


def _annotation(frame_number: int, frame: ExportFrame) -> str:
    timestamp = frame.image_time.astimezone(UTC).isoformat().replace("+00:00", "Z")
    return f"frame {frame_number:05d}\ntime  {timestamp}\npid   {frame.product_id}"


def render_frame(
    frame: ExportFrame,
    frame_number: int,
    *,
    images_dir: str | Path | None = None,
    annotate: bool = False,
) -> Image.Image:
    """Render one source image onto the fixed black RGB canvas."""
    with ingest.image_path(frame.product_id, images_dir).open("rb") as stream:
        image = pickle.load(stream)
    values = (normalize.apply_rescale(image, frame.p01, frame.p99) * 255).astype(
        np.uint8
    )
    source = Image.fromarray(values, mode="L").convert("RGB")
    canvas = Image.new(
        "RGB",
        (config.EXPORT_CANVAS_SIZE, config.EXPORT_CANVAS_SIZE),
        color=(0, 0, 0),
    )
    offset = (config.EXPORT_CANVAS_SIZE - config.EXPORT_SOURCE_SIZE) // 2
    canvas.paste(source, (offset, offset))
    if annotate:
        font = ImageFont.truetype(
            config.ANNOTATE_FONT_NAME,
            config.ANNOTATE_FONT_SIZE,
        )
        draw = ImageDraw.Draw(canvas)
        draw.multiline_text(
            config.ANNOTATE_POS_XY,
            _annotation(frame_number, frame),
            fill=config.ANNOTATE_COLOR,
            font=font,
        )
    return canvas


def export_basic(
    *,
    db_path: str | Path | None = None,
    images_dir: str | Path | None = None,
    output_dir: str | Path | None = None,
    annotate: bool = False,
    invoked_at: datetime | None = None,
    ffmpeg_runner=subprocess.run,
) -> Path:
    """Render and compile one timestamped basic export."""
    now = (invoked_at or datetime.now(UTC)).astimezone(UTC)
    root = Path(output_dir or config.OUTPUT_DIR)
    destination = root / f"export_basic_{now:%Y%m%d_%H%M%S}"
    frame_dir = destination / "images"
    frame_dir.mkdir(parents=True, exist_ok=False)
    connection = db.connect(db_path)
    try:
        frames = select_frames(connection)
    finally:
        connection.close()
    if not frames:
        raise ValueError("basic export selected no frames")
    for index, frame in enumerate(frames):
        rendered = render_frame(
            frame,
            index,
            images_dir=images_dir,
            annotate=annotate,
        )
        rendered.save(
            frame_dir / f"image_{index:05d}.png",
            compress_level=config.EXPORT_PNG_COMPRESS_LEVEL,
        )
    video_path = destination / "video.mp4"
    command = [
        "ffmpeg",
        "-y",
        "-framerate",
        str(config.EXPORT_FRAMERATE),
        "-i",
        str(frame_dir / "image_%05d.png"),
        *config.EXPORT_FFMPEG_ARGS,
        str(video_path),
    ]
    ffmpeg_runner(command, check=True)
    return destination


def run(
    *,
    name: str,
    annotate: bool = False,
    db_path: str | Path | None = None,
) -> Path:
    """Dispatch a named fixed export recipe."""
    if name != "basic":
        raise ValueError("unknown export recipe; only 'basic' is available")
    return export_basic(db_path=db_path, annotate=annotate)
