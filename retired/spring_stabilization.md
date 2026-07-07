# Retired Feature: Spring Stabilization (Path Smoothing)

This document archives the retired Spring Stabilization (elastic anchor path smoothing) feature.

## Feature Description & Mechanics
The Spring Stabilization stage smoothed out camera pointing adjustments by treating the camera path as a spring-mass system:
1. **Accumulating relative registration shifts**:
   - Starting from the first frame, it accumulates the frame-to-frame template offsets `(dx, dy)`.
2. **Spring Anchoring to COG**:
   - To prevent accumulation drift and handle isolated template match dropouts, it model an elastic spring pulling the camera coordinate toward the absolute frame Center of Gravity (COG).
   - The strength of the spring is controlled by the elastic constant `SPRING_K`.
3. **Sequence Discontinuity Detection**:
   - Detected sudden pointing slews by checking if the temporal offset exceeded a threshold (`SPRING_DISCONTINUITY_THRESHOLD`). If a slew was detected, it reset the accumulator to the new absolute COG to prevent dragging artifacts.
4. **Step Clamping**:
   - Clamped frame-to-frame adjustments to `SPRING_MAX_STEP_SIZE` to eliminate high-frequency jitter.
   - Wrote coordinates to `spring_center_x/y` in `image_analysis`.

## Files, Classes, and Methods
The feature lived in:
* **[pipeline.py](file:///home/lobdellb/repos/voyager_flyby4/src/voyager_flyby/pipeline.py)**:
  * `compute_spring_stabilization(recompute)`: Computes the spring-stabilized center coordinates for all target frames and writes them to the DB.
  * `export_spring_stabilized_images()`: Exports padded frames centered on the computed `spring_center_x/y` coordinates.
* **[stages.py](file:///home/lobdellb/repos/voyager_flyby4/src/voyager_flyby/stages.py)**:
  * `validate_spring_stabilization(db_path)`: Validator checking that `spring_center_x` is populated in the database.

---

## Code Archive

### 1. `pipeline.py` Spring Stabilization Functions
```python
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
        
    print(f"\n[Stage] Starting Spring Stabilization on {len(records)} images...")
    
    # Load computed temporal registration offsets
    objective = getattr(config, "SPRING_STABILIZATION_OBJECTIVE", "signed_gradient")
    offsets_list = cache.get_temporal_offsets_for_objective(objective)
    offsets_map = {}
    for row in offsets_list:
        offsets_map[f"{row['frame_n_id']}::{row['frame_n_plus_1_id']}"] = (row['dx'], row['dy'])
        
    k = getattr(config, "SPRING_K", 0.1)
    max_step = getattr(config, "SPRING_MAX_STEP_SIZE", 15.0)
    discontinuity_thresh = getattr(config, "SPRING_DISCONTINUITY_THRESHOLD", 60.0)
    
    spring_centers = {}
    raw_centers = {} # purely accumulated shifts (for diagnostics)
    
    # Initialize first frame
    first_row = records[0]
    first_id = first_row["img_member"]
    first_cog_x = first_row["cog_x"]
    first_cog_y = first_row["cog_y"]
    
    # Set fallback to image center if COG is invalid
    if first_cog_x is None or first_cog_x <= 0 or first_cog_y is None or first_cog_y <= 0:
        first_cog_x, first_cog_y = 500.0, 500.0
        
    spring_centers[first_id] = (first_cog_x, first_cog_y)
    raw_centers[first_id] = (first_cog_x, first_cog_y)
    
    for i in range(1, len(records)):
        prev_row = records[i - 1]
        mov_row = records[i]
        prev_id = prev_row["img_member"]
        mov_id = mov_row["img_member"]
        
        prev_spring_x, prev_spring_y = spring_centers[prev_id]
        prev_raw_x, prev_raw_y = raw_centers[prev_id]
        
        pair_key = f"{prev_id}::{mov_id}"
        cog_x = mov_row["cog_x"]
        cog_y = mov_row["cog_y"]
        cog_valid = cog_x is not None and cog_x > 0 and cog_y is not None and cog_y > 0
        
        is_discontinuous = False
        
        # Check if the pair exists in template offsets
        if pair_key not in offsets_map:
            # Slew / Dropout reset: anchor directly to COG
            is_discontinuous = True
            if cog_valid:
                spring_x, spring_y = cog_x, cog_y
                raw_x, raw_y = cog_x, cog_y
            else:
                spring_x, spring_y = prev_spring_x, prev_spring_y
                raw_x, raw_y = prev_raw_x, prev_raw_y
        else:
            dx, dy = offsets_map[pair_key]
            
            # Check for large motion discontinuities (slews)
            if np.sqrt(dx**2 + dy**2) > discontinuity_thresh:
                is_discontinuous = True
                if cog_valid:
                    spring_x, spring_y = cog_x, cog_y
                    raw_x, raw_y = cog_x, cog_y
                else:
                    spring_x, spring_y = prev_spring_x, prev_spring_y
                    raw_x, raw_y = prev_raw_x, prev_raw_y
            else:
                # Integrate offset: tentative position for current frame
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
    print(f"\n[Export Spring] Writing stabilized images to {output_dir}...")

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
        print("No target images found to export spring offsets.")
        return

    for index, row in enumerate(tqdm(records, desc="Exporting Spring JPGs")):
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

        cx = row['spring_center_x']
        cy = row['spring_center_y']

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
