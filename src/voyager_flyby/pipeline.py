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
from voyager_flyby import cache, filters, stages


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
    
    if not os.path.exists(source_path):
        print(f"  - Source path {source_path} does not exist.")
        if total_count > config.INGESTION_MIN_DB_SIZE:
            print(f"  - DB is sufficiently populated ({total_count} images). Skipping ingestion.")
            return True
        else:
            print(f"  - DB too small ({total_count} images) and no source files found to ingest.")
            return False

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
    stages.verify_stage_dependencies(cache.DB_PATH, "centering")
    records = cache.get_images(filters.FILTER_UNPROCESSED_CENTERING)
    if not records:
        print("No new images to analyze for centering.")
        if stages.STAGES["centering"].is_valid(cache.DB_PATH):
            stages.mark_stage_complete(cache.DB_PATH, "centering")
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
    
    if stages.STAGES["centering"].is_valid(cache.DB_PATH):
        stages.mark_stage_complete(cache.DB_PATH, "centering")


def flag_bad_images():
    """Loads manually identified bad images and flags them in the database."""
    stages.verify_stage_dependencies(cache.DB_PATH, "flag_bad")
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
    stages.mark_stage_complete(cache.DB_PATH, "flag_bad")


def compute_image_center_of_gravity():
    """Compute intensity-weighted centroid (COG) for each image using raw pixel values."""
    stages.verify_stage_dependencies(cache.DB_PATH, "centering")
    records = cache.get_images(filters.FILTER_UNPROCESSED_COG)
    if not records:
        print("No new images to compute COG for.")
        if stages.STAGES["centering"].is_valid(cache.DB_PATH):
            stages.mark_stage_complete(cache.DB_PATH, "centering")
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
    
    if stages.STAGES["centering"].is_valid(cache.DB_PATH):
        stages.mark_stage_complete(cache.DB_PATH, "centering")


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


def estimate_temporal_registration():
    """Stage: Run temporal registration over consecutive frame pairs."""
    stages.verify_stage_dependencies(cache.DB_PATH, "temporal_registration")
    from voyager_flyby import config
    from voyager_flyby.temporal_registration import estimate_best_offset_for_pair, estimate_all_offsets_for_pair
    import os
    import pickle
    import numpy as np
    from tqdm import tqdm
    
    # Ensure schema is synchronized
    cache.init_cache()
    
    # Get ordered target images that have pickle paths
    where_clause = f"{filters.VALID_IMAGE_WITH_PICKLE_SQL}"
    records = cache.get_images(where_clause, order_by="ORDER BY m.start_time ASC")
    
    if len(records) < 2:
        print("Not enough images to perform temporal registration.")
        return
        
    print(f"\n[Temporal Registration] Processing {len(records) - 1} consecutive image pairs...")
    
    objectives = [
        "zscore_intensity",
        "gradient_magnitude",
        "signed_gradient",
        "soft_threshold_mask",
        "softmax_objectness",
        "stacked_fusion",
        "stacked_fusion_v2"
    ]
    
    # Fetch all existing entries in memory to avoid query overhead
    conn = cache.get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT frame_n_id, frame_n_plus_1_id, objective_name FROM temporal_registration")
        rows = cursor.fetchall()
        completed = {(r[0], r[1], r[2]) for r in rows}
    except Exception as e:
        print(f"Warning: Could not fetch existing temporal registrations: {e}")
        completed = set()
    finally:
        conn.close()
        
    batch_results = []
    
    # Cache to avoid reloading the same pickle sequentially
    cached_pkl_path = None
    cached_img_arr = None
    
    for i in tqdm(range(len(records) - 1), desc="Registering pairs"):
        ref_row = records[i]
        mov_row = records[i + 1]
        
        ref_id = ref_row["img_member"]
        mov_id = mov_row["img_member"]
        
        ref_pkl = ref_row["pickle_path"]
        mov_pkl = mov_row["pickle_path"]
        
        if not ref_pkl or not os.path.exists(ref_pkl) or not mov_pkl or not os.path.exists(mov_pkl):
            # Invalidate cache if there's a missing file gap
            cached_pkl_path = None
            cached_img_arr = None
            continue
            
        all_computed = all((ref_id, mov_id, obj) in completed for obj in objectives)
        if all_computed:
            # Still update cache so if we resume processing we don't reload
            if mov_pkl == cached_pkl_path:
                pass
            else:
                try:
                    with open(mov_pkl, "rb") as f:
                        cached_img_arr = pickle.load(f)
                    cached_pkl_path = mov_pkl
                except:
                    cached_pkl_path = None
                    cached_img_arr = None
            continue
            
        # Load ref image
        if ref_pkl == cached_pkl_path and cached_img_arr is not None:
            ref_img = cached_img_arr
        else:
            try:
                with open(ref_pkl, "rb") as f:
                    ref_img = pickle.load(f)
            except Exception as e:
                print(f"Error loading ref image data for pair {ref_id} -> {mov_id}: {e}")
                cached_pkl_path = None
                cached_img_arr = None
                continue
                
        # Load mov image
        try:
            with open(mov_pkl, "rb") as f:
                mov_img = pickle.load(f)
        except Exception as e:
            print(f"Error loading mov image data for pair {ref_id} -> {mov_id}: {e}")
            cached_pkl_path = None
            cached_img_arr = None
            continue
            
        # Update cache with mov image
        cached_pkl_path = mov_pkl
        cached_img_arr = mov_img
        
        cx_ref, cy_ref = ref_row["cog_x"], ref_row["cog_y"]
        cx_mov, cy_mov = mov_row["cog_x"], mov_row["cog_y"]
        
        objectives_to_run = [obj for obj in objectives if (ref_id, mov_id, obj) not in completed]
        if objectives_to_run:
            try:
                offsets = estimate_all_offsets_for_pair(
                    ref_img, mov_img,
                    cx_ref, cy_ref,
                    cx_mov, cy_mov,
                    objectives_to_run,
                    config
                )
                for obj, res in offsets.items():
                    res.update({
                        "frame_n_id": ref_id,
                        "frame_n_plus_1_id": mov_id,
                        "objective_name": obj,
                        "search_radius_x": getattr(config, "TEMPORAL_MATCH_SEARCH_RADIUS_X", 200),
                        "search_radius_y": getattr(config, "TEMPORAL_MATCH_SEARCH_RADIUS_Y", 200),
                        "use_center_of_gravity_prior": int(getattr(config, "USE_CENTER_OF_GRAVITY_PRIOR", True))
                    })
                    batch_results.append(res)
            except Exception as e:
                print(f"Failed to match {ref_id} -> {mov_id} for objectives {objectives_to_run}: {e}")
                
        if len(batch_results) >= 50:
            cache.store_temporal_registration_results(batch_results)
            batch_results.clear()
            
    if batch_results:
        cache.store_temporal_registration_results(batch_results)
        batch_results.clear()
        
    print("[Temporal Registration] Complete.")
    stages.mark_stage_complete(cache.DB_PATH, "temporal_registration")


def export_temporal_stabilized_images(objective_name: str):
    """Export temporally stabilized images for a given objective function, annotated with frame number."""
    from voyager_flyby import config, filters
    from PIL import ImageFont, ImageDraw, Image
    import pickle
    
    output_dir = cache.DB_PATH.parent / f"temporal_stabilized_images_{objective_name}"
    output_dir.mkdir(parents=True, exist_ok=True)
    print(f"\n[Temporal Export: {objective_name}] Writing images to {output_dir}...")
    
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
    
    # Get ordered target images that have pickle paths
    where_clause = f"{filters.VALID_IMAGE_WITH_PICKLE_SQL}"
    records = cache.get_images(where_clause, order_by="ORDER BY m.start_time ASC")
    
    if not records:
        print("No images found to export.")
        return
        
    # Load offsets from database
    conn = cache.get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT frame_n_id, frame_n_plus_1_id, dx, dy FROM temporal_registration WHERE objective_name = ?",
            (objective_name,)
        )
        rows = cursor.fetchall()
        offsets = {(r[0], r[1]): (r[2], r[3]) for r in rows}
    except Exception as e:
        print(f"Error loading temporal offsets: {e}")
        offsets = {}
    finally:
        conn.close()

    # Track computed centers
    centers = {}
    
    # First frame center setup
    first_id = records[0]["img_member"]
    cx = records[0]["cog_x"]
    cy = records[0]["cog_y"]
    if cx is None or cx < 0 or cy is None or cy < 0:
        cx, cy = 500.0, 500.0
    centers[first_id] = (cx, cy)
    
    # Compute absolute alignment centers sequentially
    for i in range(1, len(records)):
        ref_id = records[i - 1]["img_member"]
        mov_id = records[i]["img_member"]
        prev_cx, prev_cy = centers[ref_id]
        
        offset = offsets.get((ref_id, mov_id))
        if offset is not None:
            dx, dy = offset
            cx = prev_cx - dx
            cy = prev_cy - dy
        else:
            # Fallback to COG if registration is missing
            cog_x = records[i]["cog_x"]
            cog_y = records[i]["cog_y"]
            if cog_x is not None and cog_x >= 0 and cog_y is not None and cog_y >= 0:
                cx, cy = cog_x, cog_y
            else:
                cx, cy = prev_cx, prev_cy
        centers[mov_id] = (cx, cy)

    # Export images
    for index, row in enumerate(tqdm(records, desc=f"Exporting {objective_name}")):
        export_path = output_dir / f"frame_{index:05d}.jpg"
        if export_path.exists():
            continue
            
        pkl_path = row["pickle_path"]
        if not pkl_path or not os.path.exists(pkl_path):
            continue
            
        try:
            with open(pkl_path, "rb") as f:
                arr = pickle.load(f)
        except Exception as e:
            print(f"Error loading image pickle: {e}")
            continue
            
        # Adjust contrast
        sample = arr[::10, ::10]
        p1, p99 = np.percentile(sample, (1, 99))
        if p99 > p1:
            arr_adj = np.clip(arr, p1, p99)
            arr_adj = (arr_adj - p1) / (p99 - p1) * 255.0
        else:
            arr_adj = arr.copy()
            
        img = Image.fromarray(arr_adj.astype(np.uint8)).convert("RGB")
        W, H = img.size
        new_W = W + getattr(config, "EXPORT_PADDING_PX", 400)
        new_H = H + getattr(config, "EXPORT_PADDING_PX", 400)
        
        cx, cy = centers[row["img_member"]]
        cx, cy = int(round(cx)), int(round(cy))
        
        offset_x = new_W // 2 - cx
        offset_y = new_H // 2 - cy
        
        new_img = Image.new("RGB", (new_W, new_H), color=(0, 0, 0))
        new_img.paste(img, (offset_x, offset_y))
        
        # Add annotations
        draw = ImageDraw.Draw(new_img)
        draw.text(getattr(config, "ANNOTATE_TEXT_POSITION", (50, 50)), f"{index:05d}", fill=getattr(config, "ANNOTATE_TEXT_COLOR", (255, 255, 255)), font=prop_font)
        
        obs_date = _parse_pvl_date(row["start_time"])
        if obs_date is not None:
            draw.text(getattr(config, "ANNOTATE_DATE_POSITION", (50, 950)), obs_date.strftime("%Y-%m-%d %H:%M:%S"),
                      fill=getattr(config, "ANNOTATE_TEXT_COLOR", (255, 255, 255)), font=prop_font)
                      
        new_img.save(export_path, format="JPEG")


def compute_spring_stabilization(recompute=False):
    """Compute spring-stabilized center coordinates for all target images using sequence-based resets."""
    from voyager_flyby import config
    stages.verify_stage_dependencies(cache.DB_PATH, "spring_stabilization")
    cache.init_cache()
    
    where_clause = f"{filters.VALID_IMAGE_WITH_PICKLE_SQL}"
    records = cache.get_images(where_clause, order_by="ORDER BY m.start_time ASC")
    
    if not records:
        print("No target images to perform spring stabilization.")
        return
        
    conn = cache.get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM image_analysis WHERE spring_center_x IS NOT NULL AND dirty_spring = 0")
        computed_count = cursor.fetchone()[0]
    except Exception:
        computed_count = 0
    finally:
        conn.close()
        
    if computed_count == len(records) and not recompute:
        print("Spring stabilization already computed for all images. Skipping...")
        return
        
    objective = getattr(config, "SPRING_STABILIZATION_OBJECTIVE", "stacked_fusion")
    k = getattr(config, "SPRING_K", 0.05)
    max_step = getattr(config, "SPRING_MAX_STEP_SIZE", 15.0)
    discontinuity_threshold = getattr(config, "SPRING_DISCONTINUITY_THRESHOLD", 1000000.0)
    
    print(f"\n[Spring Stabilization] Computing trajectories using objective '{objective}', k={k}, max_step={max_step}...")
    
    # Load temporal registration offsets from database
    conn = cache.get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT frame_n_id, frame_n_plus_1_id, dx, dy FROM temporal_registration WHERE objective_name = ?",
            (objective,)
        )
        rows = cursor.fetchall()
        offsets = {(r[0], r[1]): (r[2], r[3]) for r in rows}
    except Exception as e:
        print(f"Error loading temporal offsets: {e}")
        offsets = {}
    finally:
        conn.close()
        
    # Sequential spring update
    # 1. Initialize center of first frame
    first_row = records[0]
    first_id = first_row["img_member"]
    
    cx = first_row["cog_x"]
    cy = first_row["cog_y"]
    if cx is None or cx < 0 or cy is None or cy < 0:
        cx, cy = 500.0, 500.0
        
    spring_centers = {first_id: (cx, cy)}
    raw_centers = {first_id: (cx, cy)}
    
    # Compute sequentially
    for i in range(1, len(records)):
        ref_row = records[i - 1]
        mov_row = records[i]
        ref_id = ref_row["img_member"]
        mov_id = mov_row["img_member"]
        
        prev_spring_x, prev_spring_y = spring_centers[ref_id]
        prev_raw_x, prev_raw_y = raw_centers[ref_id]
        
        offset = offsets.get((ref_id, mov_id))
        
        # Parse times and compute gap
        t_ref = _parse_pvl_date(ref_row["start_time"])
        t_mov = _parse_pvl_date(mov_row["start_time"])
        if t_ref and t_mov:
            time_gap = abs((t_mov - t_ref).total_seconds())
        else:
            time_gap = 999999.0
            
        # Determine sequence discontinuity
        is_discontinuous = (time_gap > discontinuity_threshold) or (offset is None)
        
        cog_x = mov_row["cog_x"]
        cog_y = mov_row["cog_y"]
        cog_valid = (cog_x is not None and cog_x >= 0 and cog_y is not None and cog_y >= 0)
        
        if is_discontinuous:
            # Reset center tracking to local COG at sequence boundary or registration failure
            if cog_valid:
                spring_x = cog_x
                spring_y = cog_y
                raw_x = cog_x
                raw_y = cog_y
            else:
                spring_x = prev_spring_x
                spring_y = prev_spring_y
                raw_x = prev_raw_x
                raw_y = prev_raw_y
        else:
            # Continuous sequence: apply registration updates
            dx, dy = offset
            tentative_x = prev_spring_x - dx
            tentative_y = prev_spring_y - dy
            
            raw_x = prev_raw_x - dx
            raw_y = prev_raw_y - dy
            
            if cog_valid:
                # Apply spring pull toward COG
                spring_x = tentative_x + k * (cog_x - tentative_x)
                spring_y = tentative_y + k * (cog_y - tentative_y)
            else:
                spring_x = tentative_x
                spring_y = tentative_y
                
        # Clamp step size to prevent sudden jumps only during continuous sequence tracking
        # We compute the step relative to the registration prediction (tentative_x, tentative_y)
        # to ensure we do not clamp the camera/spacecraft motion (dx, dy).
        if not is_discontinuous:
            dx_step = spring_x - tentative_x
            dy_step = spring_y - tentative_y
            step_len = np.sqrt(dx_step**2 + dy_step**2)
            if step_len > max_step and step_len > 0:
                spring_x = tentative_x + (dx_step / step_len) * max_step
                spring_y = tentative_y + (dy_step / step_len) * max_step
            
        spring_centers[mov_id] = (spring_x, spring_y)
        raw_centers[mov_id] = (raw_x, raw_y)

    # Save to SQLite database
    print("Saving spring-stabilized center coordinates to database...")
    for row in tqdm(records, desc="Saving coordinates"):
        img_id = row["img_member"]
        sx, sy = spring_centers[img_id]
        cache.update_image_analysis_fields(
            img_id,
            spring_center_x=sx,
            spring_center_y=sy,
            dirty_spring=0
        )
        
    print("[Spring Stabilization] Trajectory computation complete.")
    stages.mark_stage_complete(cache.DB_PATH, "spring_stabilization")


def export_spring_stabilized_images():
    """Export spring-stabilized images centering them using spring coordinates, with sequence-based reset alignment."""
    from voyager_flyby import cache, filters, config
    from PIL import ImageFont, ImageDraw, Image
    import pickle
    import numpy as np
    import os
    
    output_dir = cache.DB_PATH.parent / "spring_stabilized_images"
    output_dir.mkdir(parents=True, exist_ok=True)
    print(f"\n[Spring Export] Writing images to {output_dir}...")
    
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
    
    # Get ordered target images
    where_clause = f"{filters.VALID_IMAGE_WITH_PICKLE_SQL}"
    records = cache.get_images(where_clause, order_by="ORDER BY m.start_time ASC")
    
    if not records:
        print("No target images to export.")
        return
        
    objective = getattr(config, "SPRING_STABILIZATION_OBJECTIVE", "stacked_fusion")
    discontinuity_threshold = getattr(config, "SPRING_DISCONTINUITY_THRESHOLD", 1000000.0)
    
    # Load temporal registration offsets from database
    conn = cache.get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT frame_n_id, frame_n_plus_1_id, dx, dy FROM temporal_registration WHERE objective_name = ?",
            (objective,)
        )
        rows = cursor.fetchall()
        offsets = {(r[0], r[1]): (r[2], r[3]) for r in rows}
    except Exception as e:
        print(f"Error loading temporal offsets: {e}")
        offsets = {}
    finally:
        conn.close()
        
    # Reconstruct raw accumulated registration centers for diagnostic visualization
    raw_centers = {}
    first_id = records[0]["img_member"]
    first_cx = records[0]["cog_x"]
    first_cy = records[0]["cog_y"]
    if first_cx is None or first_cx < 0 or first_cy is None or first_cy < 0:
        first_cx, first_cy = 500.0, 500.0
    raw_centers[first_id] = (first_cx, first_cy)
    
    for i in range(1, len(records)):
        ref_row = records[i - 1]
        mov_row = records[i]
        ref_id = ref_row["img_member"]
        mov_id = mov_row["img_member"]
        
        prev_raw_x, prev_raw_y = raw_centers[ref_id]
        offset = offsets.get((ref_id, mov_id))
        
        t_ref = _parse_pvl_date(ref_row["start_time"])
        t_mov = _parse_pvl_date(mov_row["start_time"])
        if t_ref and t_mov:
            time_gap = abs((t_mov - t_ref).total_seconds())
        else:
            time_gap = 999999.0
            
        is_discontinuous = (time_gap > discontinuity_threshold) or (offset is None)
        
        if is_discontinuous:
            cog_x = mov_row["cog_x"]
            cog_y = mov_row["cog_y"]
            if cog_x is not None and cog_x >= 0 and cog_y is not None and cog_y >= 0:
                raw_x = cog_x
                raw_y = cog_y
            else:
                raw_x = prev_raw_x
                raw_y = prev_raw_y
        else:
            dx, dy = offset
            raw_x = prev_raw_x - dx
            raw_y = prev_raw_y - dy
            
        raw_centers[mov_id] = (raw_x, raw_y)
        
    annotate_diagnostics = getattr(config, "SPRING_ANNOTATE_DIAGNOSTICS", True)
    
    # Export images
    for index, row in enumerate(tqdm(records, desc="Exporting spring images")):
        export_path = output_dir / f"frame_{index:05d}.jpg"
        if export_path.exists():
            continue
            
        pkl_path = row["pickle_path"]
        if not pkl_path or not os.path.exists(pkl_path):
            continue
            
        try:
            with open(pkl_path, "rb") as f:
                arr = pickle.load(f)
        except Exception as e:
            print(f"Error loading image pickle: {e}")
            continue
            
        # Adjust contrast
        sample = arr[::10, ::10]
        p1, p99 = np.percentile(sample, (1, 99))
        if p99 > p1:
            arr_adj = np.clip(arr, p1, p99)
            arr_adj = (arr_adj - p1) / (p99 - p1) * 255.0
        else:
            arr_adj = arr.copy()
            
        img = Image.fromarray(arr_adj.astype(np.uint8)).convert("RGB")
        W, H = img.size
        new_W = W + getattr(config, "EXPORT_PADDING_PX", 400)
        new_H = H + getattr(config, "EXPORT_PADDING_PX", 400)
        
        # Load spring center
        spring_x = row["spring_center_x"]
        spring_y = row["spring_center_y"]
        if spring_x is None or spring_x < 0 or spring_y is None or spring_y < 0:
            spring_x, spring_y = row["cog_x"], row["cog_y"]
            if spring_x is None or spring_x < 0 or spring_y is None or spring_y < 0:
                spring_x, spring_y = 500.0, 500.0
                
        cx, cy = int(round(spring_x)), int(round(spring_y))
        
        offset_x = new_W // 2 - cx
        offset_y = new_H // 2 - cy
        
        new_img = Image.new("RGB", (new_W, new_H), color=(0, 0, 0))
        new_img.paste(img, (offset_x, offset_y))
        
        draw = ImageDraw.Draw(new_img)
        draw.text(getattr(config, "ANNOTATE_TEXT_POSITION", (50, 50)), f"{index:05d}", fill=getattr(config, "ANNOTATE_TEXT_COLOR", (255, 255, 255)), font=prop_font)
        
        obs_date = _parse_pvl_date(row["start_time"])
        if obs_date is not None:
            draw.text(getattr(config, "ANNOTATE_DATE_POSITION", (50, 950)), obs_date.strftime("%Y-%m-%d %H:%M:%S"),
                      fill=getattr(config, "ANNOTATE_TEXT_COLOR", (255, 255, 255)), font=prop_font)
                      
        # Diagnostic overlay drawing
        if annotate_diagnostics:
            # Spring Center (green circle & crosshair)
            spring_canvas_x = new_W // 2
            spring_canvas_y = new_H // 2
            draw.ellipse([spring_canvas_x - 12, spring_canvas_y - 12, spring_canvas_x + 12, spring_canvas_y + 12], outline=(0, 255, 0), width=3)
            draw.line([spring_canvas_x - 25, spring_canvas_y, spring_canvas_x + 25, spring_canvas_y], fill=(0, 255, 0), width=2)
            draw.line([spring_canvas_x, spring_canvas_y - 25, spring_canvas_x, spring_canvas_y + 25], fill=(0, 255, 0), width=2)
            
            # COG Center (red crosshair)
            cog_x = row["cog_x"]
            cog_y = row["cog_y"]
            if cog_x is not None and cog_x >= 0 and cog_y is not None and cog_y >= 0:
                cog_canvas_x = int(round(cog_x + offset_x))
                cog_canvas_y = int(round(cog_y + offset_y))
                draw.line([cog_canvas_x - 15, cog_canvas_y, cog_canvas_x + 15, cog_canvas_y], fill=(255, 0, 0), width=2)
                draw.line([cog_canvas_x, cog_canvas_y - 15, cog_canvas_x, cog_canvas_y + 15], fill=(255, 0, 0), width=2)
                
            # Raw Registration Center (blue crosshair)
            raw_x, raw_y = raw_centers[row["img_member"]]
            raw_canvas_x = int(round(raw_x + offset_x))
            raw_canvas_y = int(round(raw_y + offset_y))
            draw.line([raw_canvas_x - 15, raw_canvas_y, raw_canvas_x + 15, raw_canvas_y], fill=(0, 100, 255), width=2)
            draw.line([raw_canvas_x, raw_canvas_y - 15, raw_canvas_x, raw_canvas_y + 15], fill=(0, 100, 255), width=2)
            
        new_img.save(export_path, format="JPEG")
        
    print("[Spring Export] Image export complete.")


def _fit_frame_pass1(args):
    """Worker helper for Pass 1 synthesis fitting."""
    pkl_path, prior_x, prior_y, prior_r = args
    import pickle
    from voyager_flyby.synthesis import fit_synthesis_to_frame
    
    try:
        with open(pkl_path, "rb") as f:
            arr = pickle.load(f)
    except Exception as e:
        return None, e
        
    try:
        # Pass config=None so it defaults to module-imported global_config
        fit = fit_synthesis_to_frame(arr, prior_x, prior_y, prior_r)
        return fit, None
    except Exception as e:
        return None, e


def _fit_frame_pass2(args):
    """Worker helper for Pass 2 synthesis fitting."""
    pkl_path, prior_x, prior_y, prior_r, fixed_angles = args
    import pickle
    from voyager_flyby.synthesis import fit_synthesis_to_frame
    
    try:
        with open(pkl_path, "rb") as f:
            arr = pickle.load(f)
    except Exception as e:
        return None, e
        
    try:
        fit = fit_synthesis_to_frame(arr, prior_x, prior_y, prior_r, fixed_angles=fixed_angles)
        return fit, None
    except Exception as e:
        return None, e


def _fit_frame_3d_pass(args):
    """Worker helper for 3D synthesis fitting."""
    pkl_path, prior_x, prior_y, prior_r, prior_inc, prior_roll, fixed_az, fixed_ph = args
    import pickle
    from voyager_flyby.synthesis import fit_synthesis_3d_to_frame
    
    try:
        with open(pkl_path, "rb") as f:
            arr = pickle.load(f)
    except Exception as e:
        return None, e
        
    try:
        fit = fit_synthesis_3d_to_frame(arr, prior_x, prior_y, prior_r, prior_inc, prior_roll, fixed_az, fixed_ph)
        return fit, None
    except Exception as e:
        return None, e


def analyze_by_synthesis(recompute=False, step=1, pass1_only=False):
    """Refines Saturn location, radius, rings, and solar angles using Analysis by Synthesis."""
    stages.verify_stage_dependencies(cache.DB_PATH, "synthesis")
    from voyager_flyby import config
    from voyager_flyby.synthesis import smooth_temporal_angles
    import pickle
    import numpy as np
    from tqdm import tqdm
    from concurrent.futures import ProcessPoolExecutor
    import os

    cache.init_cache()

    where_clause = f"{filters.VALID_IMAGE_WITH_PICKLE_SQL}"
    records = cache.get_images(where_clause, order_by="ORDER BY m.start_time ASC")

    if not records:
        print("No target images to perform analysis by synthesis.")
        return

    if step > 1:
        records = records[::step]
        print(f"[Synthesis] Subsampling dataset to every {step}-th image ({len(records)} frames).")

    conn = cache.get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM image_analysis WHERE synth_center_x IS NOT NULL AND dirty_synthesis = 0")
        computed_count = cursor.fetchone()[0]
    except Exception:
        computed_count = 0
    finally:
        conn.close()

    if computed_count == len(records) and not recompute:
        print("Analysis by synthesis already computed for all images. Skipping...")
        return

    # Prepare arguments for Pass 1
    pass1_args = []
    for row in records:
        pkl_path = row["pickle_path"]
        prior_x = row["spring_center_x"]
        prior_y = row["spring_center_y"]
        if prior_x is None or prior_x < 0 or prior_y is None or prior_y < 0:
            prior_x = row["saturn_center_x"]
            prior_y = row["saturn_center_y"]
            if prior_x is None or prior_x < 0 or prior_y is None or prior_y < 0:
                prior_x = row["cog_x"]
                prior_y = row["cog_y"]
                if prior_x is None or prior_x < 0 or prior_y is None or prior_y < 0:
                    prior_x, prior_y = 500.0, 500.0

        prior_r = row["saturn_radius"]
        if prior_r is None or prior_r <= 0:
            prior_r = 100.0
            
        pass1_args.append((pkl_path, prior_x, prior_y, prior_r))

    # Use exactly 4 processes to balance CPU load (as requested)
    max_workers = 4
    print(f"\n[Synthesis] Starting Pass 1: 11-parameter fit on {len(records)} images using {max_workers} processes...")

    pass1_fits = [None] * len(records)
    with ProcessPoolExecutor(max_workers=max_workers) as executor:
        from concurrent.futures import as_completed
        futures = {executor.submit(_fit_frame_pass1, args): idx for idx, args in enumerate(pass1_args)}
        
        for future in tqdm(as_completed(futures), total=len(futures), desc="Synthesis Pass 1"):
            idx = futures[future]
            try:
                fit, err = future.result()
            except Exception as e:
                fit, err = None, e
                
            row = records[idx]
            if err is not None or fit is None:
                if err is not None:
                    print(f"Warning: Worker failed on {row['img_member']}: {err}")
                fit = {
                    "synth_center_x": pass1_args[idx][1],
                    "synth_center_y": pass1_args[idx][2],
                    "synth_radius": pass1_args[idx][3],
                    "synth_ring_inclination": np.radians(15.0),
                    "synth_ring_roll": 0.0,
                    "synth_illum_azimuth": 0.0,
                    "synth_illum_phase": np.radians(30.0),
                    "synth_trunc_left": 0.0,
                    "synth_trunc_right": 1000.0,
                    "synth_trunc_top": 0.0,
                    "synth_trunc_bottom": 1000.0,
                    "score": 0.0
                }
            pass1_fits[idx] = fit
            
            # Write raw intermediate Pass 1 fit to database progressively!
            cache.update_synthesis_results(
                img_member=row["img_member"],
                synth_center_x=fit["synth_center_x"],
                synth_center_y=fit["synth_center_y"],
                synth_radius=fit["synth_radius"],
                synth_ring_inclination=fit["synth_ring_inclination"],
                synth_ring_roll=fit["synth_ring_roll"],
                synth_illum_azimuth=fit["synth_illum_azimuth"],
                synth_illum_phase=fit["synth_illum_phase"],
                synth_trunc_left=fit["synth_trunc_left"],
                synth_trunc_right=fit["synth_trunc_right"],
                synth_trunc_top=fit["synth_trunc_top"],
                synth_trunc_bottom=fit["synth_trunc_bottom"],
                dirty_synthesis=1 # Keep it dirty
            )

    # Enforce smooth temporal regularization using rolling median
    print("\n[Synthesis] Enforcing temporal smoothing of ring and illumination angles...")
    w_size = max(3, 25 // step)
    if w_size % 2 == 0:
        w_size += 1
    smooth_temporal_angles(pass1_fits, window_size=w_size)

    if pass1_only:
        print("\n[Synthesis] Writing Pass 1 fits to database and exiting early...")
        for idx, row in enumerate(records):
            img_member = row["img_member"]
            fit = pass1_fits[idx]
            cache.update_synthesis_results(
                img_member=img_member,
                synth_center_x=fit["synth_center_x"],
                synth_center_y=fit["synth_center_y"],
                synth_radius=fit["synth_radius"],
                synth_ring_inclination=fit["synth_ring_inclination"],
                synth_ring_roll=fit["synth_ring_roll"],
                synth_illum_azimuth=fit["synth_illum_azimuth"],
                synth_illum_phase=fit["synth_illum_phase"],
                synth_trunc_left=fit["synth_trunc_left"],
                synth_trunc_right=fit["synth_trunc_right"],
                synth_trunc_top=fit["synth_trunc_top"],
                synth_trunc_bottom=fit["synth_trunc_bottom"],
                dirty_synthesis=1 # Keep it dirty so final Pass 2 can be run later
            )
        print("[Synthesis] Pass 1 complete.")
        return

    # Prepare arguments for Pass 2
    pass2_args = []
    for idx, row in enumerate(records):
        pkl_path = row["pickle_path"]
        smoothed_fit = pass1_fits[idx]
        fixed_angles = [
            smoothed_fit["synth_ring_inclination"],
            smoothed_fit["synth_ring_roll"],
            smoothed_fit["synth_illum_azimuth"],
            smoothed_fit["synth_illum_phase"]
        ]
        prior_x = smoothed_fit["synth_center_x"]
        prior_y = smoothed_fit["synth_center_y"]
        prior_r = smoothed_fit["synth_radius"]
        
        pass2_args.append((pkl_path, prior_x, prior_y, prior_r, fixed_angles))

    print(f"\n[Synthesis] Starting Pass 2: Refined 7-parameter fit with fixed angles using {max_workers} processes...")

    final_fits = [None] * len(records)
    with ProcessPoolExecutor(max_workers=max_workers) as executor:
        from concurrent.futures import as_completed
        futures_pass2 = {executor.submit(_fit_frame_pass2, args): idx for idx, args in enumerate(pass2_args)}
        
        for future in tqdm(as_completed(futures_pass2), total=len(futures_pass2), desc="Synthesis Pass 2"):
            idx = futures_pass2[future]
            try:
                fit, err = future.result()
            except Exception as e:
                fit, err = None, e
                
            row = records[idx]
            if err is not None or fit is None:
                if err is not None:
                    print(f"Warning: Worker failed in Pass 2 on {row['img_member']}: {err}")
                fit = pass1_fits[idx]
                dirty_val = 1  # Keep it dirty because the Pass 2 fit failed/fell back
            else:
                dirty_val = 0  # Successfully completed Pass 2 fit
            final_fits[idx] = fit
            
            # Write final refined results progressively!
            cache.update_synthesis_results(
                img_member=row["img_member"],
                synth_center_x=fit["synth_center_x"],
                synth_center_y=fit["synth_center_y"],
                synth_radius=fit["synth_radius"],
                synth_ring_inclination=fit["synth_ring_inclination"],
                synth_ring_roll=fit["synth_ring_roll"],
                synth_illum_azimuth=fit["synth_illum_azimuth"],
                synth_illum_phase=fit["synth_illum_phase"],
                synth_trunc_left=fit["synth_trunc_left"],
                synth_trunc_right=fit["synth_trunc_right"],
                synth_trunc_top=fit["synth_trunc_top"],
                synth_trunc_bottom=fit["synth_trunc_bottom"],
                dirty_synthesis=dirty_val
            )

    print("[Synthesis] Done.")
    stages.mark_stage_complete(cache.DB_PATH, "synthesis", {"step": step, "pass1_only": pass1_only})


def analyze_by_3d_synthesis(recompute=False, step=1):
    """Decoupled 3D Synthesis utilizing geometry priors."""
    stages.verify_stage_dependencies(cache.DB_PATH, "synthesis3d")
    from voyager_flyby import config
    from voyager_flyby.synthesis import smooth_temporal_angles
    import pickle
    import numpy as np
    from tqdm import tqdm
    from concurrent.futures import ProcessPoolExecutor
    import os
    import pandas as pd

    cache.init_cache()

    where_clause = f"{filters.VALID_IMAGE_WITH_PICKLE_SQL}"
    records = cache.get_images(where_clause, order_by="ORDER BY m.start_time ASC")

    if not records:
        print("No target images to perform 3D analysis by synthesis.")
        return

    if step > 1:
        records = records[::step]
        print(f"[3D Synthesis] Subsampling dataset to every {step}-th image ({len(records)} frames).")

    conn = cache.get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM image_analysis WHERE synth3d_center_x IS NOT NULL AND dirty_synthesis_3d = 0")
        computed_count = cursor.fetchone()[0]
    except Exception:
        computed_count = 0
    finally:
        conn.close()

    if computed_count == len(records) and not recompute:
        print("3D Analysis by synthesis already computed for all images. Skipping...")
        return
        
    # Fetch geometry priors keyed by img_member (the path string used in
    # image_metadata). image_geometry.image_id joins to images.image_id, and
    # images.file_path = image_metadata.img_member.
    conn = cache.get_db_connection()
    df_geom = pd.read_sql(
        """
        SELECT m.img_member, g.*
        FROM image_metadata m
        JOIN images i ON i.file_path = m.img_member
        JOIN image_geometry g ON g.image_id = i.image_id
        """,
        conn,
    )
    conn.close()

    geom_lookup = df_geom.set_index("img_member").to_dict("index")

    pass_args = []
    for row in records:
        pkl_path = row["pickle_path"]
        prior_x = row["spring_center_x"]
        prior_y = row["spring_center_y"]
        if prior_x is None or prior_x < 0 or prior_y is None or prior_y < 0:
            prior_x = row["saturn_center_x"]
            prior_y = row["saturn_center_y"]
            if prior_x is None or prior_x < 0 or prior_y is None or prior_y < 0:
                prior_x = row["cog_x"]
                prior_y = row["cog_y"]
                if prior_x is None or prior_x < 0 or prior_y is None or prior_y < 0:
                    prior_x, prior_y = 500.0, 500.0

        prior_r = row["saturn_radius"]
        if prior_r is None or prior_r <= 0:
            prior_r = 100.0
            
        geom = geom_lookup.get(row["img_member"])
        if geom:
            if not pd.isna(geom.get("resolution_km_per_px")) and geom["resolution_km_per_px"]:
                prior_r = 60268.0 / geom["resolution_km_per_px"]
            if not pd.isna(geom.get("observer_ring_elevation_deg")):
                prior_inc = np.pi/2 - np.radians(geom["observer_ring_elevation_deg"])
            else:
                prior_inc = np.radians(75.0)
            prior_roll = np.radians(geom["ring_pole_position_angle_deg"]) if not pd.isna(geom.get("ring_pole_position_angle_deg")) else 0.0
            fixed_ph = np.radians(geom["phase_angle_deg"]) if not pd.isna(geom.get("phase_angle_deg")) else np.radians(30.0)
            fixed_az = 0.0 # Default to 0 for now
        else:
            prior_inc = np.radians(75.0)
            prior_roll = 0.0
            fixed_ph = np.radians(30.0)
            fixed_az = 0.0
            
        pass_args.append((pkl_path, prior_x, prior_y, prior_r, prior_inc, prior_roll, fixed_az, fixed_ph))

    max_workers = 4
    print(f"\n[3D Synthesis] Starting Decoupled 3D Fit on {len(records)} images using {max_workers} processes...")

    fits = [None] * len(records)
    with ProcessPoolExecutor(max_workers=max_workers) as executor:
        from concurrent.futures import as_completed
        futures = {executor.submit(_fit_frame_3d_pass, args): idx for idx, args in enumerate(pass_args)}
        
        for future in tqdm(as_completed(futures), total=len(futures), desc="3D Synthesis"):
            idx = futures[future]
            try:
                fit, err = future.result()
            except Exception as e:
                fit, err = None, e
                
            row = records[idx]
            if err is not None or fit is None:
                if err is not None:
                    print(f"Warning: Worker failed on {row['img_member']}: {err}")
                fit = {
                    "synth3d_center_x": pass_args[idx][1],
                    "synth3d_center_y": pass_args[idx][2],
                    "synth3d_radius": pass_args[idx][3],
                    "synth3d_ring_inclination": pass_args[idx][4],
                    "synth3d_ring_roll": pass_args[idx][5],
                    "synth3d_illum_azimuth": pass_args[idx][6],
                    "synth3d_illum_phase": pass_args[idx][7],
                    "synth3d_trunc_left": 0.0,
                    "synth3d_trunc_right": 1000.0,
                    "synth3d_trunc_top": 0.0,
                    "synth3d_trunc_bottom": 1000.0,
                    "score_3d": 0.0
                }
                dirty_val = 1  # Keep it dirty because the 3D fit failed/fell back
            else:
                dirty_val = 0  # Successfully completed 3D fit
            fits[idx] = fit
            
            # Write results
            cache.update_image_analysis_fields(
                row["img_member"],
                synth3d_center_x=fit["synth3d_center_x"],
                synth3d_center_y=fit["synth3d_center_y"],
                synth3d_radius=fit["synth3d_radius"],
                synth3d_ring_inclination=fit["synth3d_ring_inclination"],
                synth3d_ring_roll=fit["synth3d_ring_roll"],
                synth3d_illum_azimuth=fit["synth3d_illum_azimuth"],
                synth3d_illum_phase=fit["synth3d_illum_phase"],
                synth3d_trunc_left=fit["synth3d_trunc_left"],
                synth3d_trunc_right=fit["synth3d_trunc_right"],
                synth3d_trunc_top=fit["synth3d_trunc_top"],
                synth3d_trunc_bottom=fit["synth3d_trunc_bottom"],
                score_3d=fit["score_3d"],
                dirty_synthesis_3d=dirty_val
            )

    print("[3D Synthesis] Complete.")
    stages.mark_stage_complete(cache.DB_PATH, "synthesis3d", {"step": step})


def export_synthesis_images():
    """Export synthesis-centered images with fitted Saturn body & ring boundary overlays."""
    from voyager_flyby import cache, filters, config
    from PIL import ImageFont, ImageDraw, Image
    import pickle
    import numpy as np
    import os

    output_dir = cache.DB_PATH.parent / "synthesis_images"
    output_dir.mkdir(parents=True, exist_ok=True)
    print(f"\n[Synthesis Export] Writing images to {output_dir}...")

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

    where_clause = f"{filters.VALID_IMAGE_WITH_PICKLE_SQL}"
    records = cache.get_images(where_clause, order_by="ORDER BY m.start_time ASC")

    if not records:
        print("No target images to export.")
        return

    for index, row in enumerate(tqdm(records, desc="Exporting synthesis images")):
        export_path = output_dir / f"frame_{index:05d}.jpg"
        if export_path.exists():
            continue

        pkl_path = row["pickle_path"]
        if not pkl_path or not os.path.exists(pkl_path):
            continue

        try:
            with open(pkl_path, "rb") as f:
                arr = pickle.load(f)
        except Exception as e:
            print(f"Error loading image pickle: {e}")
            continue

        # Adjust contrast
        sample = arr[::10, ::10]
        p1, p99 = np.percentile(sample, (1, 99))
        if p99 > p1:
            arr_adj = np.clip(arr, p1, p99)
            arr_adj = (arr_adj - p1) / (p99 - p1) * 255.0
        else:
            arr_adj = arr.copy()

        img = Image.fromarray(arr_adj.astype(np.uint8)).convert("RGB")
        W, H = img.size
        new_W = W + getattr(config, "EXPORT_PADDING_PX", 1000)
        new_H = H + getattr(config, "EXPORT_PADDING_PX", 1000)

        cx_val = row["synth_center_x"]
        cy_val = row["synth_center_y"]

        if cx_val is None or cx_val < 0 or cy_val is None or cy_val < 0:
            cx_val = row["spring_center_x"]
            cy_val = row["spring_center_y"]
            if cx_val is None or cx_val < 0 or cy_val is None or cy_val < 0:
                cx_val, cy_val = row["cog_x"], row["cog_y"]
                if cx_val is None or cx_val < 0 or cy_val is None or cy_val < 0:
                    cx_val, cy_val = 500.0, 500.0

        cx, cy = int(round(cx_val)), int(round(cy_val))

        offset_x = new_W // 2 - cx
        offset_y = new_H // 2 - cy

        new_img = Image.new("RGB", (new_W, new_H), color=(0, 0, 0))
        new_img.paste(img, (offset_x, offset_y))

        draw = ImageDraw.Draw(new_img)
        draw.text(getattr(config, "ANNOTATE_TEXT_POSITION", (50, 50)), f"{index:05d}", fill=getattr(config, "ANNOTATE_TEXT_COLOR", (255, 255, 255)), font=prop_font)

        obs_date = _parse_pvl_date(row["start_time"])
        if obs_date is not None:
            draw.text(getattr(config, "ANNOTATE_DATE_POSITION", (50, 950)), obs_date.strftime("%Y-%m-%d %H:%M:%S"),
                      fill=getattr(config, "ANNOTATE_TEXT_COLOR", (255, 255, 255)), font=prop_font)

        # Draw overlays if radius is valid
        rad = row["synth_radius"]
        if rad is not None and rad > 0:
            ccx = new_W // 2
            ccy = new_H // 2

            # Green circle for Saturn body
            draw.ellipse([ccx - rad, ccy - rad, ccx + rad, ccy + rad], outline=(0, 255, 0), width=2)

            ring_inc = row["synth_ring_inclination"]
            ring_roll = row["synth_ring_roll"]

            if ring_inc is not None and ring_roll is not None:
                r_in = getattr(config, "SYNTHESIS_RING_INNER_RATIO", 1.11) * rad
                r_out = getattr(config, "SYNTHESIS_RING_OUTER_RATIO", 2.27) * rad

                def get_projected_ring_points(r_val):
                    pts = []
                    for theta in np.linspace(0, 2 * np.pi, 100):
                        px = r_val * (np.cos(theta) * (-np.sin(ring_roll)) - np.sin(theta) * np.cos(ring_inc) * np.cos(ring_roll))
                        py = r_val * (np.cos(theta) * np.cos(ring_roll) - np.sin(theta) * np.cos(ring_inc) * np.sin(ring_roll))
                        pts.append((ccx + px, ccy + py))
                    return pts

                # Cyan rings
                draw.polygon(get_projected_ring_points(r_out), outline=(0, 255, 255))
                draw.polygon(get_projected_ring_points(r_in), outline=(0, 255, 255))

            # Draw truncation boundary if active and within crop window bounds
            tl = row["synth_trunc_left"]
            tr = row["synth_trunc_right"]
            tt = row["synth_trunc_top"]
            tb = row["synth_trunc_bottom"]
            if tl is not None and tr is not None and tt is not None and tb is not None:
                tl_c = tl + offset_x
                tr_c = tr + offset_x
                tt_c = tt + offset_y
                tb_c = tb + offset_y
                x0, x1 = min(tl_c, tr_c), max(tl_c, tr_c)
                y0, y1 = min(tt_c, tb_c), max(tt_c, tb_c)
                draw.rectangle([x0, y0, x1, y1], outline=(255, 0, 0), width=2)

        new_img.save(export_path, format="JPEG")

    print("[Synthesis Export] Image export complete.")
