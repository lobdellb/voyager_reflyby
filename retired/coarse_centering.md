# Retired Feature: Coarse Centering (Hough & Center of Gravity)

This document archives the retired Coarse Centering (Hough Circle Transform & intensity-weighted Center of Gravity) feature.

## Feature Description & Mechanics
The Coarse Centering stage aimed to find the location and size of Saturn in each frame.
1. **Center of Gravity (COG)**:
   - Computed the intensity-weighted centroid and the RMS standard deviation of pixel values in the 2D image array.
   - Shifted intensity values using the 1st percentile of intensity as a zero-anchor to prevent cold pixels and backgrounds from pulling the centroid outside frame boundaries.
2. **Hough Circles**:
   - Blurred 8-bit contrast-clipped imagery with a Gaussian filter.
   - Performed the Hough Circle Transform (`cv2.HoughCircles`) to locate circle candidates corresponding to the planetary disk.
   - Handled cases where no circle was found by writing `-1.0` fallbacks.

## Files, Classes, and Methods
The feature lived in:
* **[pipeline.py](file:///home/lobdellb/repos/voyager_flyby4/src/voyager_flyby/pipeline.py)**:
  * `analyze_target_images_centering()`: Executes Hough Circle detection over all unprocessed target frames and stores coordinates in the database.
  * `compute_image_center_of_gravity()`: Computes intensity moment metrics (`cog_x`, `cog_y`, `cog_std`) on pickled numpy arrays and updates `image_analysis`.
  * `export_cog_centered_images()`: Helper to export images centered purely on COG coordinates for diagnostic checks.
* **[stages.py](file:///home/lobdellb/repos/voyager_flyby4/src/voyager_flyby/stages.py)**:
  * `validate_centering(db_path)`: Validator checking that `cog_x` is populated in the database.

---

## Code Archive

### 1. `pipeline.py` Centering & COG Functions
```python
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
    print(f"\n[Export COG] Writing images to {output_dir}...")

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

    records = cache.get_images(filters.FILTER_STABILIZATION_SET, order_by="ORDER BY m.START_TIME ASC")
    if not records:
        print("No target images found to export COG centers.")
        return

    for index, row in enumerate(tqdm(records, desc="Exporting COG JPGs")):
        pkl_path = row['pickle_path']
        filename = f"frame_{index:05d}.jpg"
        export_path = output_dir / filename

        if export_path.exists():
            continue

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

        img_8bit = arr_adj.astype(np.uint8)
        img = Image.fromarray(img_8bit).convert("RGB")

        W, H = img.size
        new_W = W + config.EXPORT_PADDING_PX
        new_H = H + config.EXPORT_PADDING_PX

        cx = row['cog_x']
        cy = row['cog_y']

        if cx is not None and cy is not None and cx >= 0 and cy >= 0:
            cx, cy = int(cx), int(cy)
        else:
            cx, cy = W // 2, H // 2

        offset_x = new_W // 2 - cx
        offset_y = new_H // 2 - cy

        new_img = Image.new("RGB", (new_W, new_H), color=(0, 0, 0))
        new_img.paste(img, (offset_x, offset_y))

        # Annotations
        draw = ImageDraw.Draw(new_img)
        draw.text(getattr(config, "ANNOTATE_TEXT_POSITION", (50, 50)), f"{index:05d}", fill=getattr(config, "ANNOTATE_TEXT_COLOR", (255, 255, 255)), font=prop_font)
        
        obs_date = _parse_pvl_date(row["start_time"])
        if obs_date is not None:
            draw.text(getattr(config, "ANNOTATE_DATE_POSITION", (50, 950)), obs_date.strftime("%Y-%m-%d %H:%M:%S"),
                      fill=getattr(config, "ANNOTATE_TEXT_COLOR", (255, 255, 255)), font=prop_font)

        new_img.save(export_path, format="JPEG")
```

---
Commit Hash: 4474287c1b54f9a5e5bc1b9614a7447291265e14
