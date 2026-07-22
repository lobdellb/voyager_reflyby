import datetime
import os
import pickle
import subprocess

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import voyager_flyby.config as config
from voyager_flyby.db import get_connection


def run_export(name: str, annotate: bool = False) -> None:
    if name != "basic":
        raise ValueError(f"Unknown export recipe: {name}")

    conn = get_connection(config.DB_PATH)

    # Query used metadata and normalization thresholds
    rows = conn.execute(
        """
        SELECT m.product_id, m.instrument_name, m.image_time, n.p01, n.p99
        FROM image_metadata m
        JOIN histogram_norm n ON m.product_id = n.product_id
        WHERE m.is_used = 1
        """
    ).fetchall()

    if not rows:
        print(
            "No processed images found for export. Make sure normalize stage has run successfully."
        )
        return

    # Filter camera-by-date
    filtered_rows = []
    for row in rows:
        product_id = row["product_id"]
        inst = row["instrument_name"]
        image_time = row["image_time"]

        # Parse image_time if it's stored as a string in raw results (though it should be a datetime)
        if image_time is None:
            print(f"Warning: Image {product_id} has unknown image_time (None). Skipping export.")
            continue

        if isinstance(image_time, str):
            image_time = datetime.datetime.fromisoformat(image_time)
            if image_time.tzinfo is None:
                image_time = image_time.replace(tzinfo=datetime.timezone.utc)

        # Temporal selection logic
        if config.CAMERA_SWITCH_START <= image_time < config.CAMERA_SWITCH_END:
            # Keep Wide-Angle
            if inst == config.INSTRUMENT_WA:
                filtered_rows.append(row)
        else:
            # Keep Narrow-Angle
            if inst == config.INSTRUMENT_NA:
                filtered_rows.append(row)

    # Sort chronologically by image_time, resolving ties with product_id
    # Since sqlite returns timestamps, we sort in Python to be safe.
    def get_sort_key(r):
        t = r["image_time"]
        if isinstance(t, str):
            t = datetime.datetime.fromisoformat(t)
        return (t, r["product_id"])

    filtered_rows.sort(key=get_sort_key)

    print(
        f"Export basic recipe has selected {len(filtered_rows)} frames after camera-by-date filtering."
    )
    if not filtered_rows:
        return

    # Create export directory timestamped in UTC wall clock
    now_str = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")
    run_dir = os.path.abspath(f"output/export_basic_{now_str}")
    images_dir = os.path.join(run_dir, "images")
    os.makedirs(images_dir, exist_ok=True)

    # Try loading requested annotation font, fallback to default PIL font
    font = None
    if annotate:
        try:
            # First search standard font name or path
            font = ImageFont.truetype(config.ANNOTATE_FONT_NAME, config.ANNOTATE_FONT_SIZE)
        except OSError:
            # Check if DejaVu font exists on common Linux paths
            common_paths = [
                "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
                "/usr/share/fonts/TTF/DejaVuSansMono.ttf",
            ]
            for p in common_paths:
                if os.path.exists(p):
                    try:
                        font = ImageFont.truetype(p, config.ANNOTATE_FONT_SIZE)
                        break
                    except OSError:
                        pass
            if not font:
                print(
                    f"Warning: Annotation font '{config.ANNOTATE_FONT_NAME}' not found. Falling back to default font."
                )
                font = ImageFont.load_default()

    # Process and save each frame
    for i, row in enumerate(filtered_rows):
        product_id = row["product_id"]
        p01 = row["p01"]
        p99 = row["p99"]
        image_time = row["image_time"]
        if isinstance(image_time, str):
            image_time = datetime.datetime.fromisoformat(image_time)

        pickle_path = os.path.join(config.IMAGES_DIR, f"{product_id}.pkl")

        with open(pickle_path, "rb") as f:
            image = pickle.load(f)

        # Normalize and scale to uint8 range
        denom = p99 - p01
        if denom == 0:
            norm = np.zeros_like(image)
        else:
            norm = np.clip((image - p01) / denom, 0.0, 1.0)

        frame_uint8 = (norm * 255.0).astype(np.uint8)

        # Paste onto 2000x2000 black canvas (source-centered)
        canvas = Image.new("RGB", (config.EXPORT_CANVAS_SIZE, config.EXPORT_CANVAS_SIZE), "black")
        src_img = Image.fromarray(frame_uint8, mode="L").convert("RGB")

        # Centering coordinate: (2000 - 1000) // 2 = 500
        offset = (config.EXPORT_CANVAS_SIZE - config.EXPORT_SOURCE_SIZE) // 2
        canvas.paste(src_img, (offset, offset))

        # Optional Annotation drawing
        if annotate and font:
            draw = ImageDraw.Draw(canvas)
            lines = [
                f"frame {i:05d}",
                f"time  {image_time.isoformat().rstrip('+00:00')}Z",
                f"pid   {product_id}",
            ]

            # Simple multi-line text layout
            x, y = config.ANNOTATE_POS_XY
            line_height = config.ANNOTATE_FONT_SIZE + 4
            for line in lines:
                draw.text((x, y), line, font=font, fill=config.ANNOTATE_COLOR)
                y += line_height

        # Save image frame
        frame_name = f"image_{i:05d}.png"
        canvas.save(os.path.join(images_dir, frame_name), format="PNG")

    print(f"All {len(filtered_rows)} frames exported as PNG under {images_dir}")

    # Compile with ffmpeg
    video_path = os.path.join(run_dir, "video.mp4")
    print(f"Compiling video using ffmpeg at: {video_path}")

    # ffmpeg arguments: -framerate EXPORT_FRAMERATE -i images/image_%05d.png [EXPORT_FFMPEG_ARGS] video.mp4
    ffmpeg_cmd = (
        ["ffmpeg", "-y", "-framerate", str(config.EXPORT_FRAMERATE), "-i", "images/image_%05d.png"]
        + config.EXPORT_FFMPEG_ARGS
        + ["video.mp4"]
    )

    try:
        res = subprocess.run(
            ffmpeg_cmd, cwd=run_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )
        if res.returncode == 0:
            print("Video compiled successfully.")
        else:
            print(f"ffmpeg error (code {res.returncode}):\n{res.stderr}")
    except Exception as e:
        print(f"Failed to launch ffmpeg: {e}")
