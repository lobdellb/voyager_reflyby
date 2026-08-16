"""Named export recipes and video compilation."""

from __future__ import annotations

import logging
import subprocess
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from voyager_flyby import config
from voyager_flyby.db import connect
from voyager_flyby.images import load_image

LOGGER = logging.getLogger(__name__)


def select_basic_rows(connection) -> list[Any]:
    """Select and deterministically order rows for the basic recipe."""

    candidates = connection.execute(
        """
        SELECT m.product_id, m.instrument_name, m.image_time,
               n.p01, n.p99
        FROM image_metadata AS m
        JOIN histogram_norm AS n USING (product_id)
        WHERE m.is_used = 1
        ORDER BY m.image_time ASC, m.product_id ASC
        """
    ).fetchall()
    selected = []
    for row in candidates:
        image_time = row["image_time"]
        in_wide_window = (
            config.CAMERA_SWITCH_START <= image_time < config.CAMERA_SWITCH_END
        )
        wanted = config.INSTRUMENT_WA if in_wide_window else config.INSTRUMENT_NA
        if row["instrument_name"] == wanted:
            selected.append(row)
        elif row["instrument_name"] not in {
            config.INSTRUMENT_NA,
            config.INSTRUMENT_WA,
        }:
            LOGGER.warning(
                "skipping %s with unknown instrument %r",
                row["product_id"],
                row["instrument_name"],
            )
    return selected


def rescale_to_uint8(
    image: np.ndarray,
    p01: float,
    p99: float,
) -> np.ndarray:
    if not np.isfinite(p01) or not np.isfinite(p99) or p99 <= p01:
        return np.zeros(image.shape, dtype=np.uint8)
    scaled = np.clip((image - p01) / (p99 - p01), 0.0, 1.0) * 255
    return scaled.astype(np.uint8)


def export_basic(
    *,
    db_path: Path = config.DB_PATH,
    images_dir: Path = config.IMAGES_DIR,
    output_root: Path | None = None,
    annotate: bool = False,
    invoked_at: datetime | None = None,
    runner: Callable[..., Any] = subprocess.run,
    font_loader: Callable[..., Any] = ImageFont.truetype,
) -> Path:
    """Render the fixed source-centered basic recipe and compile it."""

    timestamp = invoked_at or datetime.now(UTC)
    if timestamp.tzinfo is None:
        raise ValueError("export invocation time must be timezone-aware")
    timestamp = timestamp.astimezone(UTC)
    output_base = Path(output_root or (config.PROJECT_ROOT / "output"))
    export_dir = output_base / f"export_basic_{timestamp:%Y%m%d_%H%M%S}"
    frames_dir = export_dir / "images"
    frames_dir.mkdir(parents=True, exist_ok=False)

    connection = connect(db_path)
    try:
        rows = select_basic_rows(connection)
    finally:
        connection.close()
    if not rows:
        raise ValueError("basic export has no eligible normalized frames")

    font = (
        font_loader(config.ANNOTATE_FONT_NAME, config.ANNOTATE_FONT_SIZE)
        if annotate
        else None
    )
    source_offset = (config.EXPORT_CANVAS_SIZE - config.EXPORT_SOURCE_SIZE) // 2
    source_end = source_offset + config.EXPORT_SOURCE_SIZE
    for index, row in enumerate(rows):
        image = load_image(row["product_id"], images_dir=images_dir)
        scaled = rescale_to_uint8(image, row["p01"], row["p99"])
        canvas = np.zeros(
            (config.EXPORT_CANVAS_SIZE, config.EXPORT_CANVAS_SIZE),
            dtype=np.uint8,
        )
        canvas[source_offset:source_end, source_offset:source_end] = scaled
        rendered = Image.fromarray(canvas, mode="L").convert("RGB")
        if annotate:
            draw = ImageDraw.Draw(rendered)
            draw.multiline_text(
                config.ANNOTATE_POS_XY,
                annotation_text(index, row["image_time"], row["product_id"]),
                fill=config.ANNOTATE_COLOR,
                font=font,
            )
        rendered.save(frames_dir / f"image_{index:05d}.png")

    command: Sequence[str] = (
        "ffmpeg",
        "-y",
        "-framerate",
        str(config.EXPORT_FRAMERATE),
        "-i",
        str(frames_dir / "image_%05d.png"),
        *config.EXPORT_FFMPEG_ARGS,
        str(export_dir / "video.mp4"),
    )
    runner(command, check=True)
    return export_dir


def annotation_text(index: int, image_time: datetime, product_id: str) -> str:
    timestamp = image_time.astimezone(UTC).isoformat().replace("+00:00", "Z")
    return f"frame {index:05d}\ntime  {timestamp}\npid   {product_id}"


def run(
    *,
    name: str,
    annotate: bool = False,
) -> Path:
    if name != "basic":
        raise ValueError("unknown export recipe; only 'basic' is available")
    return export_basic(annotate=annotate)
