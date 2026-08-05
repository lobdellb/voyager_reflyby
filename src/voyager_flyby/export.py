"""Render and compile named, fixed export recipes.

Exports are derived artifacts rather than pipeline stages: they do not read or
write ``pipeline_state`` and every invocation creates a new output directory.
"""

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
from voyager_flyby.stages import ingest

LOGGER = logging.getLogger(__name__)


class ExportError(RuntimeError):
    """Raised when a requested export cannot be completed."""


@dataclass(frozen=True)
class ExportFrame:
    """The metadata and measured thresholds needed to render one frame."""

    product_id: str
    image_time: datetime
    instrument_name: str
    p01: float
    p99: float


def select_basic_frames(connection: sqlite3.Connection) -> tuple[ExportFrame, ...]:
    """Select and totally order the frames belonging to the ``basic`` recipe."""
    try:
        rows = connection.execute(
            """
            SELECT product_id, image_time, instrument_name, p01, p99
            FROM image_metadata
            JOIN histogram_norm USING (product_id)
            WHERE is_used = 1
            """
        ).fetchall()
    except sqlite3.OperationalError as exc:
        raise ExportError(
            "cannot export basic before ingest, QC, and normalize have produced "
            "image_metadata and histogram_norm"
        ) from exc

    selected: list[ExportFrame] = []
    for row in rows:
        instrument = str(row["instrument_name"])
        product_id = str(row["product_id"])
        if instrument not in {config.INSTRUMENT_NA, config.INSTRUMENT_WA}:
            LOGGER.warning(
                "skipping export product %s with unsupported instrument %r",
                product_id,
                instrument,
            )
            continue

        image_time = row["image_time"]
        if not isinstance(image_time, datetime):
            raise ExportError(
                f"export product {product_id!r} has an invalid image_time; "
                "QC-approved rows must have an aware timestamp"
            )
        image_time = _as_utc(image_time, product_id=product_id)
        inside_switch = (
            config.CAMERA_SWITCH_START <= image_time < config.CAMERA_SWITCH_END
        )
        expected_instrument = (
            config.INSTRUMENT_WA if inside_switch else config.INSTRUMENT_NA
        )
        if instrument != expected_instrument:
            continue

        selected.append(
            ExportFrame(
                product_id=product_id,
                image_time=image_time,
                instrument_name=instrument,
                p01=float(row["p01"]),
                p99=float(row["p99"]),
            )
        )

    return tuple(
        sorted(selected, key=lambda frame: (frame.image_time, frame.product_id))
    )


def rescale_image(image: np.ndarray, p01: float, p99: float) -> np.ndarray:
    """Apply the basic recipe's clipping and uint8 conversion."""
    if p01 == p99:
        return np.zeros(image.shape, dtype=np.uint8)
    if p99 < p01:
        raise ExportError(
            f"invalid normalization range: upper percentile {p99} is below {p01}"
        )
    scaled = np.clip((image - p01) / (p99 - p01), 0.0, 1.0) * 255.0
    return scaled.astype(np.uint8)


def render_frame(
    frame: ExportFrame,
    frame_index: int,
    *,
    images_dir: str | Path | None = None,
    annotate: bool = False,
) -> Image.Image:
    """Render one source-centered RGB frame for the basic recipe."""
    image = _load_image(frame.product_id, images_dir)
    if frame.p01 == frame.p99:
        LOGGER.warning(
            "rendering export product %s black because its normalization range "
            "is flat at %s",
            frame.product_id,
            frame.p01,
        )
    normalized = rescale_image(image, frame.p01, frame.p99)

    canvas = np.zeros(
        (config.EXPORT_CANVAS_SIZE, config.EXPORT_CANVAS_SIZE, 3), dtype=np.uint8
    )
    offset = (config.EXPORT_CANVAS_SIZE - config.EXPORT_SOURCE_SIZE) // 2
    stop = offset + config.EXPORT_SOURCE_SIZE
    canvas[offset:stop, offset:stop, :] = normalized[:, :, np.newaxis]
    rendered = Image.fromarray(canvas)

    if annotate:
        try:
            font = ImageFont.truetype(
                config.ANNOTATE_FONT_NAME, config.ANNOTATE_FONT_SIZE
            )
        except OSError as exc:
            raise ExportError(
                f"cannot load annotation font {config.ANNOTATE_FONT_NAME!r} "
                f"for export product {frame.product_id!r}: {exc}"
            ) from exc
        annotation = "\n".join(
            (
                f"frame {frame_index:05d}",
                f"time  {_utc_text(frame.image_time, product_id=frame.product_id)}",
                f"pid   {frame.product_id}",
            )
        )
        ImageDraw.Draw(rendered).text(
            config.ANNOTATE_POS_XY,
            annotation,
            fill=config.ANNOTATE_COLOR,
            font=font,
        )
    return rendered


def run(
    *,
    name: str = "basic",
    annotate: bool = False,
    images_dir: str | Path | None = None,
    output_dir: str | Path | None = None,
    connection: sqlite3.Connection | None = None,
    db_path: str | Path | None = None,
) -> Path:
    """Render a named recipe and return its timestamped output directory."""
    invoked_at = _now_utc()
    if name != "basic":
        raise ExportError(f"unknown export recipe {name!r}; available recipes: basic")

    owns_connection = connection is None
    if connection is None:
        connection = db.connect(db_path)
    try:
        frames = select_basic_frames(connection)
    finally:
        if owns_connection:
            connection.close()

    if not frames:
        raise ExportError("basic export selected no frames; ffmpeg was not invoked")

    output_root = Path(config.OUTPUT_DIR if output_dir is None else output_dir)
    export_dir = output_root / f"export_basic_{invoked_at:%Y%m%d_%H%M%S}"
    images_output_dir = export_dir / "images"
    try:
        images_output_dir.mkdir(parents=True, exist_ok=False)
    except FileExistsError as exc:
        raise ExportError(
            f"export output already exists for this UTC second: {export_dir}"
        ) from exc
    except OSError as exc:
        raise ExportError(
            f"cannot create export output {images_output_dir}: {exc}"
        ) from exc

    for index, frame in enumerate(frames):
        rendered = render_frame(
            frame,
            index,
            images_dir=images_dir,
            annotate=annotate,
        )
        frame_path = images_output_dir / f"image_{index:05d}.png"
        try:
            rendered.save(frame_path, format="PNG")
        except OSError as exc:
            raise ExportError(
                f"cannot save export frame for {frame.product_id!r} at "
                f"{frame_path}: {exc}"
            ) from exc

    _compile_video(images_output_dir, export_dir / "video.mp4")
    return export_dir


def _load_image(product_id: str, images_dir: str | Path | None = None) -> np.ndarray:
    path = ingest.image_path(product_id, images_dir)
    try:
        with path.open("rb") as stream:
            image = pickle.load(stream)
    except (OSError, pickle.PickleError, EOFError) as exc:
        raise ExportError(
            f"cannot load export image for {product_id!r} at {path}: {exc}"
        ) from exc
    if not isinstance(image, np.ndarray):
        raise ExportError(
            f"export image for {product_id!r} at {path} is not a numpy array"
        )
    return image


def _compile_video(images_dir: Path, video_path: Path) -> None:
    command = [
        "ffmpeg",
        "-y",
        "-framerate",
        str(config.EXPORT_FRAMERATE),
        "-i",
        str(images_dir / "image_%05d.png"),
        *config.EXPORT_FFMPEG_ARGS,
        str(video_path),
    ]
    try:
        subprocess.run(command, check=True, capture_output=True, text=True)
    except FileNotFoundError as exc:
        raise ExportError(
            "cannot compile basic export: ffmpeg executable was not found"
        ) from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or "no subprocess output").strip()
        raise ExportError(
            f"ffmpeg failed with exit code {exc.returncode} while creating "
            f"{video_path}: {detail}"
        ) from exc


def _as_utc(value: datetime, *, product_id: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ExportError(
            f"export product {product_id!r} has a naive image_time; UTC is required"
        )
    return value.astimezone(UTC)


def _utc_text(value: datetime, *, product_id: str) -> str:
    utc_value = _as_utc(value, product_id=product_id)
    return f"{utc_value.replace(tzinfo=None).isoformat()}Z"


def _now_utc() -> datetime:
    return datetime.now(UTC)


__all__ = [
    "ExportError",
    "ExportFrame",
    "render_frame",
    "rescale_image",
    "run",
    "select_basic_frames",
]
