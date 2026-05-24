import os
import tarfile
import pvl
import io
import pickle
import numpy as np
from pathlib import Path
from tqdm import tqdm
from vicar import VicarImage
from PIL import Image, ImageDraw
import cv2
from pathlib import Path
from voyager_flyby import cache, filters
from voyager_flyby import flaw_detection




def find_archives(source_dir: str):
    """Finds all .tar.gz files in the given directory."""
    source_path = Path(source_dir)
    return [p for p in source_path.iterdir() if p.name.endswith(".tar.gz")]

def extract_flat_fields(lbl_data, prefix="") -> dict:
    """Recursively flatten PVL dicts to SQLite. Deep maps get prefixed (e.g. IMAGE_LINES). Lists are JSON-stringified."""
    flat = {}
    if not hasattr(lbl_data, 'items'):
        return flat
        
    for k, v in lbl_data.items():
        key = f"{prefix}{k}" if prefix else k
        
        # 1. Recurse if it's a nested dictionary-like object
        if hasattr(v, 'items') and callable(getattr(v, 'items')):
            flat.update(extract_flat_fields(v, prefix=f"{key}_"))
            
        # 2. If it's a list/set/tuple, SQLite prefers JSON strings (Native SQLite has no pure Array type)
        elif isinstance(v, (list, tuple, set)):
            import json
            from voyager_flyby.cache import PVLJSONEncoder
            flat[key] = json.dumps(v, cls=PVLJSONEncoder)
            
        # 3. If primitive
        elif isinstance(v, (str, int, float, bool)):
            flat[key] = v
            
        # 4. Fallback for custom PVL types (datetimes, explicitly cast to string)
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
                
                # Resumability check for metadata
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
    wanted_images = set( [r['img_member'] for r in cache.get_images(filters.FILTER_WANTED_IMAGES, params=(archive_path.name,), select="m.img_member")])
    
    if not wanted_images:
        print(f"[{archive_path.name}] Pass 2: No imagery needed matching criteria.")
        return
        
    print(f"[{archive_path.name}] Pass 2: Extracting {len(wanted_images)} target images...")
    
    found_count = 0
    with tarfile.open(archive_path, "r:gz") as tar:
        for member in tqdm(tar, desc="Pass 2 - Extracting Images"):
            if member.name in wanted_images:
                # Predict the pickle path to check if it already exists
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
                    import os
                    
                    # VicarImage explicitly requires a str/Path, not a BytesIO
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
                        # Ensures the temp extracted file is unequivocally wiped from disk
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
                    # Optimization: break early if we extracted all targets from the tape
                    break

def process_archive(archive_path: Path):
    """Processes a single archive start to finish."""
    pass_1_metadata(archive_path)
    pass_2_images(archive_path)

def should_skip_ingest(source_path: str) -> bool:
    """Checks if the raw ingestion stage can be skipped based on DB state."""
    print("Checking if ingestion can be skipped...")
    
    # (a) count > 14,000
    total_count = cache.get_processed_images_count()
    if total_count <= 14000:
        print(f"  - DB too small ({total_count} <= 14000).")
        return False
        
    # (b) Every .tar.gz in source directory (excluding VGISS_5102) in DB
    source_archives = find_archives(source_path)
    # Exclude VGISS_5102.tar.gz
    required_archives = {p.name for p in source_archives if p.name != "VGISS_5102.tar.gz"}
    db_archives = cache.get_unique_archives()
    
    missing_archives = required_archives - db_archives
    if missing_archives:
        print(f"  - Missing archives in DB: {missing_archives}")
        return False
        
    # (c) All targets have pickles
    if any(cache.get_images(filters.FILTER_MISSING_PICKLES, select="1")):

        print("  - Some target images are missing extracted pickle files.")
        return False
        
    print(f"Ingestion skip conditions met (Total images: {total_count}). Skipping extraction stages.")
    return True

def export_noncentered_nonnormalized_images_for_display():
    """Stage 3: Export processed images with histogram adjustment for display/ffmpeg."""
    display_dir = cache.DB_PATH.parent / "display_images"
    display_dir.mkdir(parents=True, exist_ok=True)
    
    print(f"\n[Stage 3] Exporting images for display to {display_dir}...")
    
    records = cache.get_images(filters.FILTER_ORDERED_TARGET_IMAGES, order_by="ORDER BY m.START_TIME ASC")
    if not records:
        print("No target images found to export.")
        return
        
    for index, row in enumerate(tqdm(records, desc="Exporting PNGs")):
        pkl_path = row['pickle_path']
        if not pkl_path or not os.path.exists(pkl_path):
            continue
            
        with open(pkl_path, "rb") as f:
            arr = pickle.load(f)
            
        # Histogram Adjustment: Percentile clipping
        # Voyager images often have low contrast. We'll clip to [1st, 99th] and scale.
        # Speed optimization: sample pixels for percentile calculation
        sample = arr[::10, ::10]
        p1, p99 = np.percentile(sample, (1, 99))
        if p99 > p1:
            arr_adj = np.clip(arr, p1, p99)
            arr_adj = (arr_adj - p1) / (p99 - p1) * 255.0
        else:
            # Fallback if the image is flat
            arr_adj = arr.copy()
            
        # Convert to 8-bit
        img_8bit = arr_adj.astype(np.uint8)
        
        # Save as PNG
        export_path = display_dir / f"frame_{index:05d}.png"
        img = Image.fromarray(img_8bit)
        
        # Draw centering evaluation if available
        if 'revised_saturn_center_x' in row.keys() and row['revised_saturn_center_x'] is not None and row['revised_saturn_center_x'] >= 0:
            draw = ImageDraw.Draw(img)
            x = row['revised_saturn_center_x']
            y = row['revised_saturn_center_y']
            r = row['revised_saturn_radius']
            # Draw red circle (outline)
            draw.ellipse([x-r, y-r, x+r, y+r], outline="red", width=3)
            
        img.save(export_path)

def export_centered_nonnormalized_images_for_display():
    """Stage 3.5: Export processed centered images for display/ffmpeg."""
    display_dir = cache.DB_PATH.parent / "display_images_centered"
    display_dir.mkdir(parents=True, exist_ok=True)
    
    print(f"\n[Stage 3.5] Exporting centered images for display to {display_dir}...")
    
    records = cache.get_images(filters.FILTER_ORDERED_TARGET_IMAGES, order_by="ORDER BY m.START_TIME ASC")
    if not records:
        print("No target images found to export.")
        return
        
    for index, row in enumerate(tqdm(records, desc="Exporting Centered PNGs")):
        pkl_path = row['pickle_path']
        if not pkl_path or not os.path.exists(pkl_path):
            continue
            
        with open(pkl_path, "rb") as f:
            arr = pickle.load(f)
            
        # Histogram Adjustment: Percentile clipping
        sample = arr[::10, ::10]
        p1, p99 = np.percentile(sample, (1, 99))
        if p99 > p1:
            arr_adj = np.clip(arr, p1, p99)
            arr_adj = (arr_adj - p1) / (p99 - p1) * 255.0
        else:
            arr_adj = arr.copy()
            
        # Convert to 8-bit
        img_8bit = arr_adj.astype(np.uint8)
        img = Image.fromarray(img_8bit).convert("RGB")
        
        W, H = img.size
        # Expand frame by 500 pixels on each side
        new_W = W + 1000
        new_H = H + 1000
        
        cx = row['revised_saturn_center_x'] if 'revised_saturn_center_x' in row.keys() else None
        cy = row['revised_saturn_center_y'] if 'revised_saturn_center_y' in row.keys() else None
        
        if cx is not None and cy is not None and cx >= 0 and cy >= 0:
            cx = int(cx)
            cy = int(cy)
        else:
            cx = W // 2
            cy = H // 2
            
        target_cx = new_W // 2
        target_cy = new_H // 2
        
        offset_x = target_cx - cx
        offset_y = target_cy - cy
        
        new_img = Image.new("RGB", (new_W, new_H), color=(0, 0, 0))
        new_img.paste(img, (offset_x, offset_y))
        
        # Save as PNG
        export_path = display_dir / f"frame_{index:05d}.png"
        
        # Draw centering evaluation if available on the new canvas
        # if 'revised_saturn_center_x' in row.keys() and row['revised_saturn_center_x'] is not None and row['revised_saturn_center_x'] >= 0:
        #     draw = ImageDraw.Draw(new_img)
        #     # The planet center is now placed at target_cx, target_cy
        #     x = target_cx
        #     y = target_cy
        #     r = row['revised_saturn_radius']
        #     # Draw red circle (outline)
        #     draw.ellipse([x-r, y-r, x+r, y+r], outline="red", width=3)
            
        new_img.save(export_path)

def export_centered_normalized_images_for_display(filename_format="numeric"):
    """Stage 3.6: Export processed centered images with linear contrast normalization for display/ffmpeg."""
    display_dir = cache.DB_PATH.parent / "display_images_centered_normalized"
    display_dir.mkdir(parents=True, exist_ok=True)
    
    print(f"\n[Stage 3.6] Exporting centered normalized images for display to {display_dir}...")
    
    # We query all target images sorted by starts
    records = cache.get_images(filters.FILTER_ORDERED_TARGET_IMAGES, order_by="ORDER BY m.START_TIME ASC")
    
    if not records:
        print("No target images found to export.")
        return
        
    for index, row in enumerate(tqdm(records, desc="Exporting Centered Normalized JPGs")):
        pkl_path = row['pickle_path']
        if not pkl_path or not os.path.exists(pkl_path):
            continue
            
        with open(pkl_path, "rb") as f:
            arr = pickle.load(f)
            
        # Get normalization parameters
        bp = row['norm_black_point'] if 'norm_black_point' in row.keys() else None
        wp = row['norm_white_point'] if 'norm_white_point' in row.keys() else None
        
        if bp is not None and wp is not None and bp >= 0 and wp >= 0:
            scale_span = max(float(wp) - float(bp), 1e-6)
            arr_adj = np.clip((arr.astype(float) - float(bp)) / scale_span, 0.0, 1.0) * 255.0
        else:
            # Fallback Histogram Adjustment: Percentile clipping
            sample = arr[::10, ::10]
            p1, p99 = np.percentile(sample, (1, 99))
            if p99 > p1:
                arr_adj = np.clip(arr, p1, p99)
                arr_adj = (arr_adj - p1) / (p99 - p1) * 255.0
            else:
                arr_adj = arr.copy()
            
        # Convert to 8-bit
        img_8bit = arr_adj.astype(np.uint8)
        img = Image.fromarray(img_8bit).convert("RGB")
        
        W, H = img.size
        # Expand frame by 500 pixels on each side
        new_W = W + 1000
        new_H = H + 1000
        
        cx = row['revised_saturn_center_x'] if 'revised_saturn_center_x' in row.keys() else None
        cy = row['revised_saturn_center_y'] if 'revised_saturn_center_y' in row.keys() else None
        
        # Temporal override
        if 'temporal_accepted' in row.keys() and row['temporal_accepted']:
            cx = row['temporal_center_x']
            cy = row['temporal_center_y']
        
        if cx is not None and cy is not None and cx >= 0 and cy >= 0:
            cx = int(cx)
            cy = int(cy)
        else:
            cx = W // 2
            cy = H // 2
            
        target_cx = new_W // 2
        target_cy = new_H // 2
        
        offset_x = target_cx - cx
        offset_y = target_cy - cy
        
        new_img = Image.new("RGB", (new_W, new_H), color=(0, 0, 0))
        new_img.paste(img, (offset_x, offset_y))
        
        # Save as JPG
        if filename_format == "original":
            base_name = os.path.basename(str(row['img_member']))
            stem = base_name.rsplit('.', 1)[0]
            filename = f"{stem}.jpg"
        else:
            filename = f"frame_{index:05d}.jpg"
            
        export_path = display_dir / filename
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
            
        # Normalization for Hough Circles (8-bit)
        sample = arr[::10, ::10]
        p1, p99 = np.percentile(sample, (1, 99))
        if p99 > p1:
            arr_adj = np.clip(arr, p1, p99)
            arr_adj = (arr_adj - p1) / (p99 - p1) * 255.0
        else:
            arr_adj = arr.copy()
            
        img_8bit = arr_adj.astype(np.uint8)
        
        # Preprocessing: Gaussian Blur helps reduce noise/scanlines
        img_blurred = cv2.GaussianBlur(img_8bit, (9, 9), 2)
        
        # Hough Circle Transform
        # dp: inverse ratio of accumulator resolution to image resolution
        # minDist: min distance between centers of detected circles
        # param1: higher threshold of Canny edge detector
        # param2: accumulator threshold (smaller = more false circles)
        circles = cv2.HoughCircles(
            img_blurred, 
            cv2.HOUGH_GRADIENT, 
            dp=1.2, 
            minDist=100, 
            # param1:float = 50,  # best combo I could come up with
            # param2:float = 44,
            param1=50, 
            param2=30, 
            minRadius=20, 
            maxRadius=600
        )
        
        if circles is not None:
            # We take the strongest detection (first one)
            circles = np.float32(circles[0])
            best_circle = circles[0]
            cache.update_image_analysis_fields(
                row['img_member'], 
                saturn_center_x=float(best_circle[0]), 
                saturn_center_y=float(best_circle[1]), 
                saturn_radius=float(best_circle[2]),
                dirty_centering=0, dirty_centering_revised=1, dirty_histograms=1, dirty_normalization=1, dirty_temporal_stabilization=1
            )
        else:
            # Mark as not detected to avoid re-processing
            # We use a special marker or just 0/None? 
            # The user said: "store 'not detected', you'll need handling elsewhere for that"
            # I'll store -1 for coordinates if not found.
            cache.update_image_analysis_fields(
                row['img_member'], 
                saturn_center_x=-1.0, 
                saturn_center_y=-1.0, 
                saturn_radius=-1.0,
                dirty_centering=0, dirty_centering_revised=1, dirty_histograms=1, dirty_normalization=1, dirty_temporal_stabilization=1
            )

def analyze_target_images_centering_revised():
    """
    Stage 2.6: Run Hough Circle Transform but constrain radius based on learned parameters.
    See src/analysis/analyze_radius.py and generated radius_vs_time.png.
    """
    records = cache.get_images(filters.FILTER_UNPROCESSED_REVISED_CENTERING)
    if not records:
        print("No new images to analyze for revised centering.")
        return
        
    print(f"\n[Stage 2.6] Analyzing {len(records)} images for revised centering...")
    
    from datetime import datetime, timezone
    
    # Model: R(t) = A / sqrt((t - t0)^2 + B) + C
    A = 6032.80
    t0_days = 81.48
    B = 24.86
    C = -6.59
    baseline_date = datetime(1980, 8, 23, tzinfo=timezone.utc)
    
    for row in tqdm(records, desc="Revised Centering"):
        pkl_path = row['pickle_path']
        if not pkl_path or not os.path.exists(pkl_path):
            continue
            
        start_time_str = row['START_TIME']
        t_days = 0.0
        if start_time_str:
            if start_time_str.endswith('Z'):
                start_time_str = start_time_str[:-1] + '+00:00'
            try:
                obs_date = datetime.fromisoformat(start_time_str)
                if obs_date.tzinfo is None:
                    obs_date = obs_date.replace(tzinfo=timezone.utc)
                t_days = (obs_date - baseline_date).total_seconds() / 86400.0
            except Exception:
                pass
                
        predicted_r = A / np.sqrt((t_days - t0_days)**2 + B) + C
        predicted_r = max(20.0, float(predicted_r))
        
        instrument_str = str(row['instrument_name']).upper() if 'instrument_name' in row.keys() else ""
        if "WIDE ANGLE" in instrument_str:
            # ISS Wide Angle Camera focal length is 200mm, Narrow Angle is 1500mm
            # The planet appears approximately 7.5x smaller
            predicted_r = predicted_r / ( 0.0037 / 0.0004496 )
        
        min_radius = max(10, int(predicted_r - 50))
        max_radius = int(predicted_r + 50)
        
        with open(pkl_path, "rb") as f:
            arr = pickle.load(f)
            
        sample = arr[::10, ::10]
        p1, p99 = np.percentile(sample, (1, 99))
        if p99 > p1:
            arr_adj = np.clip(arr, p1, p99)
            arr_adj = (arr_adj - p1) / (p99 - p1) * 255.0
        else:
            arr_adj = arr.copy()
            
        img_8bit = arr_adj.astype(np.uint8)
        img_blurred = cv2.GaussianBlur(img_8bit, (9, 9), 2)
        
        circles = cv2.HoughCircles(
            img_blurred, 
            cv2.HOUGH_GRADIENT, 
            dp=1.2, 
            minDist=100, 
            param1=50, 
            param2=30, 
            minRadius=min_radius, 
            maxRadius=max_radius
        )
        
        if circles is not None:
            circles = np.float32(circles[0])
            best_circle = circles[0]
            cache.update_image_analysis_fields(
                row['img_member'], 
                revised_saturn_center_x=float(best_circle[0]), 
                revised_saturn_center_y=float(best_circle[1]), 
                revised_saturn_radius=float(best_circle[2]),
                dirty_centering_revised=0, dirty_histograms=1, dirty_normalization=1, dirty_temporal_stabilization=1
            )
        else:
            cache.update_image_analysis_fields(
                row['img_member'], 
                revised_saturn_center_x=-1.0, 
                revised_saturn_center_y=-1.0, 
                revised_saturn_radius=-1.0,
                dirty_centering_revised=0, dirty_histograms=1, dirty_normalization=1, dirty_temporal_stabilization=1
            )

def analyze_target_image_histograms():
    """
    Stage 2.7: Calculate and store 256-bin histograms for Saturn and non-Saturn regions.
    """
    records = cache.get_images(filters.FILTER_UNPROCESSED_HISTOGRAMS, joins="LEFT JOIN image_analysis a USING(img_member) LEFT JOIN image_histograms h ON m.img_member = h.img_member")
    if not records:
        print("No new images to analyze for histograms.")
        return
        
    print(f"\n[Stage 2.7] Analyzing {len(records)} images for histograms...")
    
    for row in tqdm(records, desc="Calculating Histograms"):
        pkl_path = row['pickle_path']
        if not pkl_path or not os.path.exists(pkl_path):
            continue
            
        with open(pkl_path, "rb") as f:
            arr = pickle.load(f)
            
        # Account for signed 16-bit integers: clip negatives to 0, cast to int, right shift by 8, then clip to 255.
        arr_8bit = np.clip(np.maximum(arr, 0).astype(int) >> 8, 0, 255)
        
        r = row['revised_saturn_radius']
        
        if r is None or r < 0:
            # Saturn not detected
            is_saturn_detected = False
            saturn_hist = [0] * 256
            not_saturn_hist = np.bincount(arr_8bit.ravel(), minlength=256)[:256].tolist()
        else:
            is_saturn_detected = True
            H, W = arr_8bit.shape
            y, x = np.ogrid[:H, :W]
            cx = row['revised_saturn_center_x']
            cy = row['revised_saturn_center_y']
            
            dist = np.sqrt((x - cx)**2 + (y - cy)**2)
            mask_saturn = dist <= r
            
            saturn_hist = np.bincount(arr_8bit[mask_saturn], minlength=256)[:256].tolist()
            not_saturn_hist = np.bincount(arr_8bit[~mask_saturn], minlength=256)[:256].tolist()
            
        cache.insert_image_histograms(row['img_member'], saturn_hist, not_saturn_hist, is_saturn_detected)
        cache.update_image_analysis_fields(row['img_member'], dirty_histograms=0)

def analyze_image_normalization():
    """
    Stage 2.8: Compute and store linear contrast normalization parameters for each image.
    """
    records = cache.get_images(filters.FILTER_UNPROCESSED_NORMALIZATION)
    if not records:
        print("No new images to analyze for normalization.")
        return
        
    print(f"\n[Stage 2.8] Analyzing {len(records)} images for normalization...")
    
    from voyager_flyby.normalization import normalize_saturn_image
    
    for row in tqdm(records, desc="Calculating Normalization"):
        pkl_path = row['pickle_path']
        if not pkl_path or not os.path.exists(pkl_path):
            continue
            
        with open(pkl_path, "rb") as f:
            arr = pickle.load(f)
            
        r = row['revised_saturn_radius']
        cx = row['revised_saturn_center_x']
        cy = row['revised_saturn_center_y']
        
        if r is None or r <= 0 or cx is None or cx < 0:
            # Saturn not detected, mark with sentinel values
            cache.update_image_analysis_fields(row['img_member'], norm_black_point=-1.0, norm_white_point=-1.0, norm_n_saturn=0, norm_n_bg=0, dirty_normalization=0)
            continue
            
        _, black_point, white_point, n_saturn, n_bg = normalize_saturn_image(
            arr, cx, cy, r
        )
        
        if black_point is None or white_point is None:
            # Not enough valid pixels
            cache.update_image_analysis_fields(row['img_member'], norm_black_point=-1.0, norm_white_point=-1.0, norm_n_saturn=n_saturn, norm_n_bg=n_bg, dirty_normalization=0)
        else:
            cache.update_image_analysis_fields(row['img_member'], norm_black_point=black_point, norm_white_point=white_point, norm_n_saturn=n_saturn, norm_n_bg=n_bg, dirty_normalization=0)

def stage_calibrate_quality_baseline():
    """Phase 1: load known-good frames, compute baseline, persist."""
    existing_baseline = cache.get_quality_baseline()
    if existing_baseline is not None:
        print("\n[Phase 1 Quality] Quality baseline already calibrated. Skipping.")
        return
        
    print("\n[Phase 1 Quality] Calibrating quality metrics baseline using known-good examples...")
    
    good_dir = Path("/home/lobdellb/garbage/saturn_goods")
    if not good_dir.exists():
        print("Good examples directory not found. Cannot calibrate quality baseline.")
        return
        
    good_pngs = [p.name for p in good_dir.glob("frame_*.png")]
    if not good_pngs:
        print("No frame_*.png images found in good examples directory.")
        return
        
    # Get the ordered frames so we can look up by index
    records = cache.get_images(filters.FILTER_ORDERED_TARGET_IMAGES, order_by="ORDER BY m.START_TIME ASC")
    
    good_arrays = []
    
    for png_name in good_pngs:
        # Extract integer from frame_XXXXX.png
        idx_str = png_name.replace("frame_", "").replace(".png", "")
        idx = int(idx_str)
        
        if idx >= len(records):
            print(f"Index {idx} out of bounds for records. Skipping.")
            continue
            
        row = records[idx]
        pkl_path = row['pickle_path']
        if pkl_path and os.path.exists(pkl_path):
            with open(pkl_path, "rb") as f:
                arr = pickle.load(f)
                good_arrays.append(arr)
                
    if not good_arrays:
        print("Failed to load any arrays for the good examples.")
        return
        
    baseline = flaw_detection.calibrate_baseline(good_arrays)
    cache.save_quality_baseline(baseline)
    print("Baseline calibrated and saved.")

def stage_frame_quality_detection():
    """Phase 2: load frame, validate saturn, extract metrics, detect flaws."""
    baseline = cache.get_quality_baseline()
    if baseline is None:
        print("\n[Phase 2 Quality] No quality baseline found. Run phase 1 first.")
        return
        
    records = cache.get_images(filters.FILTER_UNPROCESSED_QUALITY)
    if not records:
        print("No new images to run quality detection on.")
        return
        
    print(f"\n[Phase 2 Quality] Running quality flaw detection on {len(records)} images...")
    
    render_base_dir = cache.DB_PATH.parent.parent / "flaw_detection"
    
    for row in tqdm(records, desc="Detecting Flaws"):
        pkl_path = row['pickle_path']
        if not pkl_path or not os.path.exists(pkl_path):
            continue
            
        with open(pkl_path, "rb") as f:
            arr = pickle.load(f)
            
        cx = row['revised_saturn_center_x'] if 'revised_saturn_center_x' in row.keys() else None
        cy = row['revised_saturn_center_y'] if 'revised_saturn_center_y' in row.keys() else None
        r = row['revised_saturn_radius'] if 'revised_saturn_radius' in row.keys() else None
        
        saturn_geom = None
        if cx is not None and cy is not None and r is not None and r > 0 and cx >= 0:
            saturn_geom = (cx, cy, r)
            
        label, reasons, metrics = flaw_detection.detect_flaws(arr, baseline, saturn_geom)
        
        # Render
        out_dir = render_base_dir / label
        out_path = out_dir / Path(pkl_path).name.replace(".pkl", ".png")
        render_path = flaw_detection.render_labeled_frame(arr, label, reasons, out_path)
        
        import json
        cache.update_image_analysis_fields(row['img_member'], quality_label=label, quality_reasons=json.dumps(reasons), quality_row_structure_z=metrics.get('row_structure_z'), quality_row_jump_max=metrics.get('row_jump_max'), quality_row_jump_count=metrics.get('row_jump_count'), quality_global_std=metrics.get('global_std'), quality_robust_range=metrics.get('robust_range'), quality_high_clip_frac=metrics.get('high_clip_frac'), quality_low_clip_frac=metrics.get('low_clip_frac'), quality_bright_frac=metrics.get('bright_frac'), quality_background_bright_frac=metrics.get('background_bright_frac'), quality_saturn_robust_range=metrics.get('saturn_robust_range'), quality_flaw_render_path=str(render_path) if render_path else None)


def flag_bad_images():
    """Loads manually identified bad images and flags them in the database to be ignored."""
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


