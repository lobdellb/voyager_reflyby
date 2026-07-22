"""Named, untracked export recipes."""

from __future__ import annotations

import logging
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from voyager_flyby import config, db, images

LOGGER = logging.getLogger(__name__)


def _basic_rows(connection):
    rows = connection.execute(
        """
        SELECT image_metadata.*, histogram_norm.p01, histogram_norm.p99
        FROM image_metadata
        JOIN histogram_norm USING (product_id)
        WHERE is_used = 1
        ORDER BY image_time ASC, product_id ASC
        """
    )
    selected = []
    for row in rows:
        in_switch_window = (
            config.CAMERA_SWITCH_START <= row["image_time"] < config.CAMERA_SWITCH_END
        )
        required = config.INSTRUMENT_WA if in_switch_window else config.INSTRUMENT_NA
        if row["instrument_name"] not in {config.INSTRUMENT_NA, config.INSTRUMENT_WA}:
            LOGGER.warning(
                "skipping %s with unknown instrument %s",
                row["product_id"],
                row["instrument_name"],
            )
        elif row["instrument_name"] == required:
            selected.append(row)
    return selected


def _font():
    try:
        return ImageFont.truetype(config.ANNOTATE_FONT_NAME, config.ANNOTATE_FONT_SIZE)
    except OSError as error:
        raise RuntimeError(
            f"annotation font is unavailable: {config.ANNOTATE_FONT_NAME}"
        ) from error


def _frame(row, index: int, *, annotate: bool, font=None) -> Image.Image:
    source = images.rescale(
        images.load(row["product_id"]), float(row["p01"]), float(row["p99"])
    )
    canvas = np.zeros(
        (config.EXPORT_CANVAS_SIZE, config.EXPORT_CANVAS_SIZE), dtype=np.uint8
    )
    offset = (config.EXPORT_CANVAS_SIZE - config.EXPORT_SOURCE_SIZE) // 2
    end = offset + config.EXPORT_SOURCE_SIZE
    canvas[offset:end, offset:end] = source
    output = Image.fromarray(canvas, mode="L").convert("RGB")
    if annotate:
        timestamp = row["image_time"].astimezone(UTC).isoformat().replace("+00:00", "Z")
        text = f"frame {index:05d}\ntime  {timestamp}\npid   {row['product_id']}"
        ImageDraw.Draw(output).multiline_text(
            config.ANNOTATE_POS_XY,
            text,
            fill=config.ANNOTATE_COLOR,
            font=font,
        )
    return output


def export_basic(
    *,
    annotate: bool = False,
    connection=None,
    invoked_at: datetime | None = None,
    run_ffmpeg: bool = True,
) -> Path:
    owns_connection = connection is None
    if connection is None:
        connection = db.connect()
    try:
        rows = _basic_rows(connection)
        if not rows:
            raise ValueError("basic export selected no frames")
        invoked_at = (invoked_at or datetime.now(UTC)).astimezone(UTC)
        output = config.OUTPUT_DIR / f"export_basic_{invoked_at:%Y%m%d_%H%M%S}"
        frames_dir = output / "images"
        frames_dir.mkdir(parents=True, exist_ok=False)
        font = _font() if annotate else None
        for index, row in enumerate(rows):
            frame = _frame(row, index, annotate=annotate, font=font)
            frame.save(frames_dir / f"image_{index:05d}.png")

        if run_ffmpeg:
            command = [
                "ffmpeg",
                "-y",
                "-framerate",
                str(config.EXPORT_FRAMERATE),
                "-i",
                str(frames_dir / "image_%05d.png"),
                *config.EXPORT_FFMPEG_ARGS,
                str(output / "video.mp4"),
            ]
            subprocess.run(command, check=True)
        return output
    finally:
        if owns_connection:
            connection.close()


def run(name: str, *, annotate: bool = False) -> Path:
    if name != "basic":
        raise ValueError(f"unknown export recipe: {name}")
    return export_basic(annotate=annotate)
