"""Named, untracked image-sequence and video exports."""

from __future__ import annotations

import logging
import sqlite3
import subprocess
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from voyager_flyby import config
from voyager_flyby.db import connect
from voyager_flyby.stages.normalize import load_image, rescale_uint8

LOGGER = logging.getLogger(__name__)


def basic_rows(connection: sqlite3.Connection) -> list[sqlite3.Row]:
    rows = connection.execute(
        """
        SELECT
            product_id, image_time, instrument_name, p01, p99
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
        expected = config.INSTRUMENT_WA if in_switch_window else config.INSTRUMENT_NA
        if row["instrument_name"] not in {
            config.INSTRUMENT_NA,
            config.INSTRUMENT_WA,
        }:
            LOGGER.warning(
                "skipping %s with unexpected instrument %r",
                row["product_id"],
                row["instrument_name"],
            )
            continue
        if row["instrument_name"] == expected:
            selected.append(row)
    return selected


def _timestamp_text(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def render_frame(
    image: np.ndarray,
    low: float,
    high: float,
    *,
    frame_number: int,
    image_time: datetime,
    product_id: str,
    annotate: bool,
) -> Image.Image:
    grayscale = rescale_uint8(image, low, high)
    canvas = np.zeros(
        (config.EXPORT_CANVAS_SIZE, config.EXPORT_CANVAS_SIZE, 3),
        dtype=np.uint8,
    )
    offset = (config.EXPORT_CANVAS_SIZE - config.EXPORT_SOURCE_SIZE) // 2
    stop = offset + config.EXPORT_SOURCE_SIZE
    canvas[offset:stop, offset:stop] = grayscale[:, :, np.newaxis]
    rendered = Image.fromarray(canvas, mode="RGB")
    if annotate:
        font = ImageFont.truetype(
            config.ANNOTATE_FONT_NAME,
            config.ANNOTATE_FONT_SIZE,
        )
        text = (
            f"frame {frame_number:05d}\n"
            f"time  {_timestamp_text(image_time)}\n"
            f"pid   {product_id}"
        )
        ImageDraw.Draw(rendered).multiline_text(
            config.ANNOTATE_POS_XY,
            text,
            fill=config.ANNOTATE_COLOR,
            font=font,
        )
    return rendered


def ffmpeg_command(images_directory: Path, output_path: Path) -> list[str]:
    return [
        "ffmpeg",
        "-y",
        "-framerate",
        str(config.EXPORT_FRAMERATE),
        "-i",
        str(images_directory / "image_%05d.png"),
        *config.EXPORT_FFMPEG_ARGS,
        str(output_path),
    ]


def run(
    *,
    name: str = "basic",
    annotate: bool = False,
    now: datetime | None = None,
    connection: sqlite3.Connection | None = None,
    command_runner: Callable[..., Any] = subprocess.run,
) -> Path:
    if name != "basic":
        raise ValueError("the only export recipe in this turn is 'basic'")
    instant = (now or datetime.now(UTC)).astimezone(UTC)
    root = Path("output") / f"export_{name}_{instant:%Y%m%d_%H%M%S}"
    images_directory = root / "images"
    images_directory.mkdir(parents=True, exist_ok=False)

    owns_connection = connection is None
    connection = connection or connect()
    try:
        rows = basic_rows(connection)
        if not rows:
            raise ValueError("the basic export query selected no frames")
        for index, row in enumerate(rows):
            frame = render_frame(
                load_image(row["product_id"]),
                row["p01"],
                row["p99"],
                frame_number=index,
                image_time=row["image_time"],
                product_id=row["product_id"],
                annotate=annotate,
            )
            frame.save(images_directory / f"image_{index:05d}.png")
    finally:
        if owns_connection:
            connection.close()

    video_path = root / "video.mp4"
    command_runner(
        ffmpeg_command(images_directory, video_path),
        check=True,
    )
    return root
