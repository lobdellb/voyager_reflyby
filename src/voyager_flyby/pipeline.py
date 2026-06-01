import os
import tarfile
import pvl
import pickle
import numpy as np
from datetime import datetime, timezone
from pathlib import Path
from tqdm import tqdm
from vicar import VicarImage
from PIL import Image, ImageDraw
import cv2
from voyager_flyby import cache, filters


def _parse_pvl_date(date_str):
    """Parse PVL/PDS observation timestamps.

    Tries ordinal (YYYY-DOY) formats first — the standard for Voyager PDS labels —
    then falls back to ISO 8601. Returns None if all formats fail.
    """
    if not date_str:
        return None
    s = str(date_str).strip().rstrip('Z')
    for fmt in (
        "%Y-%jT%H:%M:%S.%f",
        "%Y-%jT%H:%M:%S",
        "%Y-%j %H:%M:%S.%f",
        "%Y-%j %H:%M:%S",
        "%Y-%j",
    ):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            pass
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return None


def find_archives(source_dir: str):
    """Finds all .tar.gz files in the given directory."""
    source_path = Path(source_dir)
    return [p for p in source_path.iterdir() if p.name.endswith(".tar.gz")]

def extract_flat_fields(lbl_data, prefix="") -> dict:
    """Recursively flatten PVL dicts to SQLite. Deep maps get prefixed. Lists are JSON-stringified."""
    flat = {}
    if not hasattr(lbl_data, 'items'):
        return flat

    for k, v in lbl_data.items():
        key = f"{prefix}{k}" if prefix else k

        if hasattr(v, 'items') and callable(getattr(v, 'items')):
            flat.update(extract_flat_fields(v, prefix=f"{key}_"))
        elif isinstance(v, (list, tuple, set)):
            import json
            from voyager_flyby.cache import PVLJSONEncoder
            flat[key] = json.dumps(v, cls=PVLJSONEncoder)
        elif isinstance(v, (str, int, float, bool)):
            flat[key] = v
        else:
            flat[key] = str(v)

    return flat

def get_field_any_case(data, key: str):
    """Helper to safely get PVL fields which could be nested or None."""
    try:
        if hasattr(data, 'get'):
            val = data.get(key)
            if val is not None:
                return val
            for k in data.keys():
                if str(k).upper() == key.upper():
                    return data[k]
    except Exception:
        pass
    return None

def pass_1_metadata(archive_path: Path):
    """Iterates the archive once sequentially, ingesting LBL metadata into SQLite."""
    print(f"\n[{archive_path.name}] Pass 1: Scanning metadata...")
    with tarfile.open(archive_path, "r:gz") as tar:
        for member in tqdm(tar, desc="Pass 1 - Scanning Tape"):
            if "GEOMED.LBL" in member.name:
                img_name = member.name.replace(".LBL", ".IMG")

                if cache.is_metadata_processed(img_name):
                    continue

                fc = tar.extractfile(member)
                if not fc:
                    continue

                content = fc.read().decode('utf-8', errors='ignore')
                try:
                    lbl_data = pvl.loads(content)
                except Exception as e:
                    print(f"Failed to parse PVL for {member.name}: {e}")
                    continue

                target = get_field_any_case(lbl_data, "TARGET_NAME")
                instrument = get_field_any_case(lbl_data, "INSTRUMENT_NAME")

                instrument_str = str(instrument).upper()
                is_target = ("SATURN" in str(target).upper() and
                             "IMAGING SCIENCE SUBSYSTEM" in instrument_str)

                if is_target:
                    flat = extract_flat_fields(lbl_data)
                    cache.record_metadata(
                        archive=archive_path.name,
                        lbl_member=member.name,
                        img_member=img_name,
                        is_target=True,
                        target_name=str(target),
                        instrument_name=str(instrument),
                        lbl_data=lbl_data,
                        flat_fields=flat
                    )

def pass_2_images(archive_path: Path):
    """Iterates the archive a second time sequentially, extracting only approved imagery."""
    wanted_images = set([r['img_member'] for r in cache.get_images(filters.FILTER_WANTED_IMAGES, params=(archive_path.name,), select="m.img_member")])

    if not wanted_images:
        print(f"[{archive_path.name}] Pass 2: No imagery needed matching criteria.")
        return

    print(f"[{archive_path.name}] Pass 2: Extracting {len(wanted_images)} target images...")

    found_count = 0
    with tarfile.open(archive_path, "r:gz") as tar:
        for member in tqdm(tar, desc="Pass 2 - Extracting Images"):
            if member.name in wanted_images:
                base_name = member.name.split('/')[-1].replace('.IMG', '')
                pkl_name = f"{archive_path.name.replace('.tar.gz', '')}_{base_name}.pkl"
                pkl_path = cache.FILE_CACHE_DIR / pkl_name

                if pkl_path.exists():
                    cache.update_pickle_path(member.name, str(pkl_path))
                    found_count += 1
                    if found_count >= len(wanted_images):
                        break
                    continue

                fc = tar.extractfile(member)
                if not fc:
                    continue

                try:
                    import tempfile

                    # VicarImage requires a str/Path, not a BytesIO
                    with tempfile.NamedTemporaryFile(delete=False, suffix=".img") as tmp:
                        tmp.write(fc.read())
                        tmp_name = tmp.name

                    try:
                        try:
                            vi = VicarImage.from_file(tmp_name)
                        except AttributeError:
                            vi = VicarImage(tmp_name)

                        if hasattr(vi, 'get_2d_array'):
                            arr = vi.get_2d_array()
                        elif hasattr(vi, 'data_2d'):
                            arr = vi.data_2d
                        else:
                            arr = np.asarray(vi)
                    finally:
                        if os.path.exists(tmp_name):
                            os.remove(tmp_name)

                except Exception as e:
                    print(f"Failed to load image {member.name}: {e}")
                    cache.update_pickle_path(member.name, "ERROR_DURING_EXTRACTION")
                    continue

                with open(pkl_path, "wb") as f:
                    pickle.dump(arr, f)

                cache.update_pickle_path(member.name, str(pkl_path))

                found_count += 1
                if found_count >= len(wanted_images):
                    break

def process_archive(archive_path: Path):
    """Processes a single archive start to finish."""
    pass_1_metadata(archive_path)
    pass_2_images(archive_path)

def should_skip_ingest(source_path: str) -> bool:
    """Checks if the raw ingestion stage can be skipped based on DB state."""
    print("Checking if ingestion can be skipped...")

    from voyager_flyby import config
    total_count = cache.get_processed_images_count()
    if total_count <= config.INGESTION_MIN_DB_SIZE:
        print(f"  - DB too small ({total_count} <= {config.INGESTION_MIN_DB_SIZE}).")
        return False

    source_archives = find_archives(source_path)
    required_archives = {p.name for p in source_archives if p.name != "VGISS_5102.tar.gz"}
    db_archives = cache.get_unique_archives()

    missing_archives = required_archives - db_archives
    if missing_archives:
        print(f"  - Missing archives in DB: {missing_archives}")
        return False

    if any(cache.get_images(filters.FILTER_MISSING_PICKLES, select="1")):
        print("  - Some target images are missing extracted pickle files.")
        return False

    print(f"Ingestion skip conditions met (Total images: {total_count}). Skipping extraction stages.")
    return True


def export_centered_normalized_images_for_display(filename_format="numeric"):
    """Export images for display/ffmpeg.

    Centers on saturn_center_x/y if available (from Stage 2.5), otherwise uses image center.
    Normalizes using per-image percentile clipping.
    Skips frames whose output file already exists (resumable).
    """
    from voyager_flyby import config
    from PIL import ImageFont

    display_dir = cache.DB_PATH.parent / "display_images_centered_normalized"
    display_dir.mkdir(parents=True, exist_ok=True)
    print(f"\n[Export] Writing images to {display_dir}...")

    def _load_font(path, size):
        try:
            return ImageFont.truetype(path, size)
        except IOError:
            return None

    prop_font = (
        _load_font("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 60)
        or _load_font("arial.ttf", 60)
        or ImageFont.load_default()
    )

    records = cache.get_images(filters.FILTER_ORDERED_TARGET_IMAGES, order_by="ORDER BY m.START_TIME ASC")
    if not records:
        print("No target images found to export.")
        return

    for index, row in enumerate(tqdm(records, desc="Exporting JPGs")):
        pkl_path = row['pickle_path']

        if filename_format == "original":
            base_name = os.path.basename(str(row['img_member']))
            stem = base_name.rsplit('.', 1)[0]
            filename = f"{stem}.jpg"
        else:
            filename = f"frame_{index:05d}.jpg"
        export_path = display_dir / filename

        cache.update_image_analysis_fields(row['img_member'], display_frame_index=index)

        if export_path.exists():
            continue

        if not pkl_path or not os.path.exists(pkl_path):
            continue

        with open(pkl_path, "rb") as f:
            arr = pickle.load(f)

        # Percentile normalization
        sample = arr[::10, ::10]
        p1, p99 = np.percentile(sample, (1, 99))
        if p99 > p1:
            arr_adj = np.clip(arr, p1, p99)
            arr_adj = (arr_adj - p1) / (p99 - p1) * 255.0
        else:
            arr_adj = arr.copy()

        img_8bit = arr_adj.astype(np.uint8)
        img = Image.fromarray(img_8bit).convert("RGB")

        W, H = img.size
        new_W = W + config.EXPORT_PADDING_PX
        new_H = H + config.EXPORT_PADDING_PX

        cx = row['saturn_center_x'] if 'saturn_center_x' in row.keys() else None
        cy = row['saturn_center_y'] if 'saturn_center_y' in row.keys() else None

        if cx is not None and cy is not None and cx >= 0 and cy >= 0:
            cx, cy = int(cx), int(cy)
        else:
            cx, cy = W // 2, H // 2

        offset_x = new_W // 2 - cx
        offset_y = new_H // 2 - cy

        new_img = Image.new("RGB", (new_W, new_H), color=(0, 0, 0))
        new_img.paste(img, (offset_x, offset_y))

        if config.ANNOTATE_IMAGE_NUMBER or config.ANNOTATE_IMAGE_DATE:
            draw = ImageDraw.Draw(new_img)

            if config.ANNOTATE_IMAGE_NUMBER:
                if filename.startswith("frame_") and filename.endswith(".jpg"):
                    img_num = filename[6:-4]
                else:
                    img_num = filename.split('.')[0]
                draw.text(config.ANNOTATE_TEXT_POSITION, img_num, fill=config.ANNOTATE_TEXT_COLOR, font=prop_font)

            if config.ANNOTATE_IMAGE_DATE:
                obs_date = _parse_pvl_date(row['start_time'] if 'start_time' in row.keys() else None)
                if obs_date is not None:
                    draw.text(config.ANNOTATE_DATE_POSITION, obs_date.strftime("%Y-%m-%d %H:%M:%S"),
                              fill=config.ANNOTATE_TEXT_COLOR, font=prop_font)

        new_img.save(export_path, format="JPEG")


def analyze_target_images_centering():
    """Stage 2.5: Run Hough Circle Transform to find Saturn's center and radius."""
    records = cache.get_images(filters.FILTER_UNPROCESSED_CENTERING)
    if not records:
        print("No new images to analyze for centering.")
        return

    print(f"\n[Stage 2.5] Analyzing {len(records)} images for centering...")

    for row in tqdm(records, desc="Analyzing Centering"):
        pkl_path = row['pickle_path']
        if not pkl_path or not os.path.exists(pkl_path):
            continue

        with open(pkl_path, "rb") as f:
            arr = pickle.load(f)

        p1, p99 = np.percentile(arr, (1, 99))
        if p99 > p1:
            arr_adj = np.clip(arr, p1, p99)
            arr_adj = (arr_adj - p1) / (p99 - p1) * 255.0
        else:
            arr_adj = arr.copy()

        img_8bit = arr_adj.astype(np.uint8)
        img_blurred = cv2.GaussianBlur(img_8bit, (5, 5), 1)

        from voyager_flyby import config
        circles = cv2.HoughCircles(
            img_blurred,
            cv2.HOUGH_GRADIENT,
            dp=config.HOUGH_DP,
            minDist=config.HOUGH_MIN_DIST,
            param1=config.HOUGH_PARAM1,
            param2=config.HOUGH_PARAM2,
            minRadius=config.HOUGH_MIN_RADIUS,
            maxRadius=config.HOUGH_MAX_RADIUS
        )

        if circles is not None:
            circles = np.float32(circles[0])
            best_circle = circles[0]
            cache.update_image_analysis_fields(
                row['img_member'],
                saturn_center_x=float(best_circle[0]),
                saturn_center_y=float(best_circle[1]),
                saturn_radius=float(best_circle[2]),
                dirty_centering=0,
            )
        else:
            cache.update_image_analysis_fields(
                row['img_member'],
                saturn_center_x=-1.0,
                saturn_center_y=-1.0,
                saturn_radius=-1.0,
                dirty_centering=0,
            )


def flag_bad_images():
    """Loads manually identified bad images and flags them in the database."""
    bad_images_file = Path("data/saturn_bad_images.json")
    if not bad_images_file.exists():
        print("No saturn_bad_images.json found, skipping flagging bad images.")
        return

    print(f"\n[Stage] Flagging known bad images...")
    import json
    with open(bad_images_file, "r") as f:
        bad_filenames = json.load(f)

    if bad_filenames:
        cache.update_flagged_bad_images(bad_filenames)
        print(f"Flagged {len(bad_filenames)} images as bad.")


def compute_image_center_of_gravity():
    """Compute intensity-weighted centroid (COG) for each image using raw pixel values."""
    records = cache.get_images(filters.FILTER_UNPROCESSED_COG)
    if not records:
        print("No new images to compute COG for.")
        return

    print(f"\n[COG] Computing center of gravity for {len(records)} images...")

    for row in tqdm(records, desc="Computing COG"):
        pkl_path = row['pickle_path']
        if not pkl_path or not os.path.exists(pkl_path):
            continue

        with open(pkl_path, "rb") as f:
            arr = pickle.load(f).astype(np.float64)

        # Shift so the darkest pixel = 0. Prevents negative calibrated values
        # from pulling the centroid outside image bounds. Using the 1st percentile
        # rather than the minimum makes this robust to single cold-pixel outliers.
        arr = arr - np.percentile(arr, 1)

        total = arr.sum()
        if total <= 0:
            cache.update_image_analysis_fields(
                row['img_member'], cog_x=-1.0, cog_y=-1.0, cog_std=-1.0, dirty_cog=0
            )
            continue

        h, w = arr.shape
        ys, xs = np.mgrid[0:h, 0:w]

        cog_x = float((xs * arr).sum() / total)
        cog_y = float((ys * arr).sum() / total)

        dist_sq = (xs - cog_x) ** 2 + (ys - cog_y) ** 2
        cog_std = float(np.sqrt((arr * dist_sq).sum() / total))

        cache.update_image_analysis_fields(
            row['img_member'], cog_x=cog_x, cog_y=cog_y, cog_std=cog_std, dirty_cog=0
        )


def export_cog_centered_images():
    """Export COG-centered images to data/cache/cog_centered_images/, annotated with frame number."""
    from voyager_flyby import config
    from PIL import ImageFont

    output_dir = cache.DB_PATH.parent / "cog_centered_images"
    output_dir.mkdir(parents=True, exist_ok=True)
    print(f"\n[COG Export] Writing images to {output_dir}...")

    def _load_font(path, size):
        try:
            return ImageFont.truetype(path, size)
        except IOError:
            return None

    prop_font = (
        _load_font("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 60)
        or _load_font("arial.ttf", 60)
        or ImageFont.load_default()
    )

    records = cache.get_images(
        filters.FILTER_VALID_COG,
        order_by="ORDER BY m.START_TIME ASC"
    )
    if not records:
        print("No COG-computed images found to export. Run cog-centering first.")
        return

    for index, row in enumerate(tqdm(records, desc="Exporting COG images")):
        export_path = output_dir / f"frame_{index:05d}.jpg"
        if export_path.exists():
            continue

        pkl_path = row['pickle_path']
        if not pkl_path or not os.path.exists(pkl_path):
            continue

        with open(pkl_path, "rb") as f:
            arr = pickle.load(f)

        sample = arr[::10, ::10]
        p1, p99 = np.percentile(sample, (1, 99))
        if p99 > p1:
            arr_adj = np.clip(arr, p1, p99)
            arr_adj = (arr_adj - p1) / (p99 - p1) * 255.0
        else:
            arr_adj = arr.copy()

        img = Image.fromarray(arr_adj.astype(np.uint8)).convert("RGB")
        W, H = img.size
        new_W = W + config.EXPORT_PADDING_PX
        new_H = H + config.EXPORT_PADDING_PX

        cog_x = row['cog_x']
        cog_y = row['cog_y']
        if cog_x is not None and cog_x >= 0 and cog_y is not None and cog_y >= 0:
            cx, cy = int(round(cog_x)), int(round(cog_y))
        else:
            cx, cy = W // 2, H // 2

        offset_x = new_W // 2 - cx
        offset_y = new_H // 2 - cy

        new_img = Image.new("RGB", (new_W, new_H), color=(0, 0, 0))
        new_img.paste(img, (offset_x, offset_y))

        draw = ImageDraw.Draw(new_img)
        draw.text(config.ANNOTATE_TEXT_POSITION, f"{index:05d}", fill=config.ANNOTATE_TEXT_COLOR, font=prop_font)

        obs_date = _parse_pvl_date(row['start_time'] if 'start_time' in row.keys() else None)
        if obs_date is not None:
            draw.text(config.ANNOTATE_DATE_POSITION, obs_date.strftime("%Y-%m-%d %H:%M:%S"),
                      fill=config.ANNOTATE_TEXT_COLOR, font=prop_font)

        new_img.save(export_path, format="JPEG")
