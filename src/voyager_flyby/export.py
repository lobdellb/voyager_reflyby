"""Untracked named export recipes for Voyager image sequences."""

from __future__ import annotations

import logging
import pickle
import sqlite3
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from PIL.ImageFont import FreeTypeFont

from voyager_flyby import config
from voyager_flyby.image_ops import rescale_uint8

LOGGER = logging.getLogger(__name__)


class ExportError(RuntimeError):
    """Raised when an export recipe cannot produce its requested output."""


@dataclass(frozen=True, slots=True)
class ExportFrame:
    """One selected and normalized metadata row for the basic recipe."""

    product_id: str
    instrument_name: str
    image_time: datetime
    p01: float
    p99: float


@dataclass(frozen=True, slots=True)
class ExportResult:
    """Paths and frame count produced by one export invocation."""

    run_dir: Path
    images_dir: Path
    video_path: Path
    frame_count: int


def select_basic_frames(connection: sqlite3.Connection) -> tuple[ExportFrame, ...]:
    """Return camera-filtered basic frames in deterministic timeline order."""
    rows = connection.execute(
        """
        SELECT product_id, instrument_name, image_time, p01, p99
        FROM image_metadata
        JOIN histogram_norm USING (product_id)
        WHERE is_used = 1
        ORDER BY image_time ASC, product_id ASC
        """
    )
    selected: list[ExportFrame] = []
    for row in rows:
        instrument = row["instrument_name"]
        if instrument not in (config.INSTRUMENT_NA, config.INSTRUMENT_WA):
            LOGGER.warning(
                "skipping product %s with unexpected instrument %r",
                row["product_id"],
                instrument,
            )
            continue
        image_time = row["image_time"]
        expected_instrument = (
            config.INSTRUMENT_WA
            if config.CAMERA_SWITCH_START <= image_time < config.CAMERA_SWITCH_END
            else config.INSTRUMENT_NA
        )
        if instrument != expected_instrument:
            continue
        selected.append(
            ExportFrame(
                product_id=row["product_id"],
                instrument_name=instrument,
                image_time=image_time,
                p01=float(row["p01"]),
                p99=float(row["p99"]),
            )
        )
    return tuple(selected)


def export_recipe(
    connection: sqlite3.Connection,
    name: str = "basic",
    *,
    annotate: bool = False,
    images_dir: Path | None = None,
    output_dir: Path | None = None,
    invoked_at: datetime | None = None,
    ffmpeg_executable: str = "ffmpeg",
) -> ExportResult:
    """Run one named export recipe and return its newly created output paths."""
    try:
        recipe = RECIPES[name]
    except KeyError as error:
        raise ExportError(f"unknown export recipe: {name!r}") from error
    return recipe(
        connection,
        annotate=annotate,
        images_dir=config.IMAGES_DIR if images_dir is None else images_dir,
        output_dir=(
            config.PROJECT_ROOT / "output" if output_dir is None else output_dir
        ),
        invoked_at=datetime.now(UTC) if invoked_at is None else invoked_at,
        ffmpeg_executable=ffmpeg_executable,
    )


def _export_basic(
    connection: sqlite3.Connection,
    *,
    annotate: bool,
    images_dir: Path,
    output_dir: Path,
    invoked_at: datetime,
    ffmpeg_executable: str,
) -> ExportResult:
    timestamp = _as_utc(invoked_at).strftime("%Y%m%d_%H%M%S")
    run_dir = output_dir / f"export_basic_{timestamp}"
    frame_dir = run_dir / "images"
    output_dir.mkdir(parents=True, exist_ok=True)
    run_dir.mkdir()
    frame_dir.mkdir()

    frames = select_basic_frames(connection)
    font = _load_annotation_font() if annotate else None
    for index, frame in enumerate(frames):
        with (images_dir / f"{frame.product_id}.pkl").open("rb") as stream:
            image = pickle.load(stream)
        scaled = rescale_uint8(image, frame.p01, frame.p99)
        canvas = _centered_rgb_canvas(scaled)
        output_image = Image.fromarray(canvas)
        if annotate:
            ImageDraw.Draw(output_image).multiline_text(
                config.ANNOTATE_POS_XY,
                _annotation_text(index, frame),
                fill=config.ANNOTATE_COLOR,
                font=font,
            )
        output_image.save(frame_dir / f"image_{index:05d}.png")

    video_path = run_dir / "video.mp4"
    arguments = [
        ffmpeg_executable,
        "-y",
        "-framerate",
        str(config.EXPORT_FRAMERATE),
        "-i",
        "images/image_%05d.png",
        *config.EXPORT_FFMPEG_ARGS,
        "video.mp4",
    ]
    try:
        subprocess.run(arguments, cwd=run_dir, check=True)
    except FileNotFoundError as error:
        raise ExportError(
            f"ffmpeg executable not found: {ffmpeg_executable!r}"
        ) from error
    except subprocess.CalledProcessError as error:
        raise ExportError(f"ffmpeg failed with exit code {error.returncode}") from error

    return ExportResult(
        run_dir=run_dir,
        images_dir=frame_dir,
        video_path=video_path,
        frame_count=len(frames),
    )


def _centered_rgb_canvas(image: np.ndarray) -> np.ndarray:
    canvas = np.zeros(
        (config.EXPORT_CANVAS_SIZE, config.EXPORT_CANVAS_SIZE, 3),
        dtype=np.uint8,
    )
    offset = (config.EXPORT_CANVAS_SIZE - config.EXPORT_SOURCE_SIZE) // 2
    end = offset + config.EXPORT_SOURCE_SIZE
    canvas[offset:end, offset:end] = image[:, :, np.newaxis]
    return canvas


def _annotation_text(index: int, frame: ExportFrame) -> str:
    timestamp = _as_utc(frame.image_time).isoformat().replace("+00:00", "Z")
    return f"frame {index:05d}\ntime  {timestamp}\npid   {frame.product_id}"


def _load_annotation_font() -> FreeTypeFont:
    try:
        return ImageFont.truetype(config.ANNOTATE_FONT_NAME, config.ANNOTATE_FONT_SIZE)
    except OSError as error:
        raise ExportError(
            "cannot load annotation font "
            f"{config.ANNOTATE_FONT_NAME!r} at size {config.ANNOTATE_FONT_SIZE}"
        ) from error


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ExportError("export timestamps must be timezone-aware")
    return value.astimezone(UTC)


type Recipe = Callable[..., ExportResult]

RECIPES: dict[str, Recipe] = {"basic": _export_basic}
