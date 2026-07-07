# Retired Feature: Temporal Registration (Pairwise Tracking)

This document archives the retired Temporal Registration (Pairwise template tracking) feature.

## Feature Description & Mechanics
The Temporal Registration stage estimated the relative camera shift between consecutive frames:
1. **Template Extraction**:
   - Cropped a $T \times T$ ROI centered on the reference frame's Saturn center (or COG).
2. **Search Window**:
   - Cropped a larger window in the next consecutive frame, padded by search radii $Rx, Ry$.
3. **Correlation Objectives**:
   - Computes Normalised Cross Correlation (`cv2.matchTemplate`) using various objective representation maps:
     - `zscore_intensity`: standard Z-scored raw pixels.
     - `gradient_magnitude`: Z-scored Sobel gradient magnitudes.
     - `signed_gradient`: dual horizontal/vertical Z-scored gradient components.
     - `soft_threshold_mask`: sigmoid soft threshold mask to weight edges.
     - `softmax_objectness`: softmax scaled objectness maps.
     - `stacked_fusion` and `stacked_fusion_v2`: combined multi-objective averages.
4. **Offset Extraction**:
   - Extracted the peak position $(dx, dy)$ and estimated the validation metrics `score_gap` (peak value minus second-best out-of-neighborhood peak value) and `is_best_on_search_boundary`.
   - Wrote result rows to `temporal_offsets` table in the database.

## Files, Classes, and Methods
The feature lived in:
* **[temporal_registration.py](file:///home/lobdellb/repos/voyager_flyby4/src/voyager_flyby/temporal_registration.py)**: Contains all the mapping and correlation computation helper functions.
  * `safe_crop_and_pad(img, ymin, ymax, xmin, xmax, pad_val)`
  * `build_zscore_intensity(img, eps)`
  * `build_gradient_magnitude(img, eps)`
  * `build_signed_gradient(img, eps)`
  * `build_soft_threshold_mask(img, config)`
  * `build_softmax_objectness(img, tau)`
  * `estimate_best_offset_for_pair(ref_img, mov_img, cx_ref, cy_ref, cx_mov, cy_mov, objective_name, config)`
  * `estimate_all_offsets_for_pair(ref_img, mov_img, cx_ref, cy_ref, cx_mov, cy_mov, objectives_to_run, config)`
* **[pipeline.py](file:///home/lobdellb/repos/voyager_flyby4/src/voyager_flyby/pipeline.py)**:
  * `estimate_temporal_registration()`: Runs template correlation over all ordered frame pairs sequentially and writes them to the DB.
  * `export_temporal_stabilized_images(objective_name)`: Exports images stabilized frame-to-frame by accumulating the relative offsets of a given objective.
* **[stages.py](file:///home/lobdellb/repos/voyager_flyby4/src/voyager_flyby/stages.py)**:
  * `validate_temporal_registration(db_path)`: Validator checking that `temporal_offsets` table has rows.
* **[test_temporal_registration.py](file:///home/lobdellb/repos/voyager_flyby4/tests/test_temporal_registration.py)**: Unit tests for template matching.
* **[test_temporal_export.py](file:///home/lobdellb/repos/voyager_flyby4/tests/test_temporal_export.py)**: Unit tests for alignment accumulation export.

---

## Code Archive

### 1. `src/voyager_flyby/temporal_registration.py`
```python
import numpy as np
import cv2

def safe_crop_and_pad(img, ymin, ymax, xmin, xmax, pad_val=0.0):
    H, W = img.shape
    top_pad = max(0, -ymin)
    bottom_pad = max(0, ymax - H)
    left_pad = max(0, -xmin)
    right_pad = max(0, xmax - W)
    
    y1 = max(0, ymin)
    y2 = min(H, ymax)
    x1 = max(0, xmin)
    x2 = min(W, xmax)
    
    if y1 >= y2 or x1 >= x2:
        return np.full((ymax - ymin, xmax - xmin), pad_val, dtype=img.dtype)
        
    crop = img[y1:y2, x1:x2]
    
    if top_pad > 0 or bottom_pad > 0 or left_pad > 0 or right_pad > 0:
        padded = cv2.copyMakeBorder(
            crop, top_pad, bottom_pad, left_pad, right_pad,
            cv2.BORDER_CONSTANT, value=float(pad_val)
        )
        return padded
    return crop


def build_zscore_intensity(img, eps=1e-8):
    mean = np.mean(img)
    std = np.std(img)
    return (img - mean) / (std + eps)


def build_gradient_magnitude(img, eps=1e-8):
    img_32 = img.astype(np.float32)
    gx = cv2.Sobel(img_32, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(img_32, cv2.CV_32F, 0, 1, ksize=3)
    G = np.sqrt(gx**2 + gy**2)
    mean = np.mean(G)
    std = np.std(G)
    return (G - mean) / (std + eps)


def build_signed_gradient(img, eps=1e-8):
    img_32 = img.astype(np.float32)
    gx = cv2.Sobel(img_32, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(img_32, cv2.CV_32F, 0, 1, ksize=3)
    gx_mean = np.mean(gx)
    gx_std = np.std(gx)
    gy_mean = np.mean(gy)
    gy_std = np.std(gy)
    
    gx_norm = (gx - gx_mean) / (gx_std + eps)
    gy_norm = (gy - gy_mean) / (gy_std + eps)
    return np.stack([gx_norm, gy_norm], axis=-1)


def build_soft_threshold_mask(img, config):
    percentile = getattr(config, "SOFT_THRESHOLD_PERCENTILE", 70)
    std_fraction = getattr(config, "SOFT_THRESHOLD_SOFTNESS_STD_FRACTION", 0.25)
    
    thresh = np.percentile(img, percentile)
    std_val = np.std(img)
    softness = max(std_val * std_fraction, 1e-8)
    
    x = (img - thresh) / softness
    x_clipped = np.clip(x, -50.0, 50.0)
    S = 1.0 / (1.0 + np.exp(-x_clipped))
    
    mean = np.mean(S)
    std_s = np.std(S)
    return (S - mean) / (std_s + 1e-8)


def build_softmax_objectness(img, tau=10.0):
    img_max = np.max(img)
    img_min = np.min(img)
    if img_max > img_min:
        img_norm = (img - img_min) / (img_max - img_min)
    else:
        img_norm = img.copy()
        
    x = img_norm * tau
    exp_x = np.exp(x - np.max(x))
    S = exp_x / max(np.sum(exp_x), 1e-8)
    
    mean = np.mean(S)
    std_s = np.std(S)
    return (S - mean) / (std_s + 1e-8)


def estimate_best_offset_for_pair(
    ref_img: np.ndarray,
    mov_img: np.ndarray,
    cx_ref: float,
    cy_ref: float,
    cx_mov: float,
    cy_mov: float,
    objective_name: str,
    config
) -> dict:
    H_ref, W_ref = ref_img.shape
    H_mov, W_mov = mov_img.shape
    
    if cx_ref is not None and cx_ref > 0 and cy_ref is not None and cy_ref > 0:
        c_x_ref = cx_ref
        c_y_ref = cy_ref
    else:
        c_x_ref = W_ref / 2.0
        c_y_ref = H_ref / 2.0
        
    use_prior = getattr(config, "USE_CENTER_OF_GRAVITY_PRIOR", True)
    has_mov_cog = cx_mov is not None and cx_mov > 0 and cy_mov is not None and cy_mov > 0
    has_ref_cog = cx_ref is not None and cx_ref > 0 and cy_ref is not None and cy_ref > 0
    
    if use_prior and has_mov_cog and has_ref_cog:
        c_x_mov = cx_mov
        c_y_mov = cy_mov
    else:
        c_x_mov = c_x_ref
        c_y_mov = c_y_ref
        
    T = getattr(config, "TEMPORAL_MATCH_TEMPLATE_SIZE", 400)
    Rx = getattr(config, "TEMPORAL_MATCH_SEARCH_RADIUS_X", 200)
    Ry = getattr(config, "TEMPORAL_MATCH_SEARCH_RADIUS_Y", 200)
    
    ymin_ref = int(round(c_y_ref)) - T // 2
    ymax_ref = ymin_ref + T
    xmin_ref = int(round(c_x_ref)) - T // 2
    xmax_ref = xmin_ref + T
    
    ymin_mov = int(round(c_y_mov)) - (T // 2 + Ry)
    ymax_mov = ymin_mov + T + 2 * Ry
    xmin_mov = int(round(c_x_mov)) - (T // 2 + Rx)
    xmax_mov = xmin_mov + T + 2 * Rx
    
    ref_crop = safe_crop_and_pad(ref_img, ymin_ref, ymax_ref, xmin_ref, xmax_ref).astype(np.float32)
    mov_crop = safe_crop_and_pad(mov_img, ymin_mov, ymax_mov, xmin_mov, xmax_mov).astype(np.float32)
    
    ref_clean = ref_crop - ref_crop.min()
    mov_clean = mov_crop - mov_crop.min()
    
    if objective_name == "zscore_intensity":
        ref_repr = build_zscore_intensity(ref_clean)
        mov_repr = build_zscore_intensity(mov_clean)
        score_map = cv2.matchTemplate(mov_repr, ref_repr, cv2.TM_CCOEFF_NORMED)
        
    elif objective_name == "gradient_magnitude":
        ref_repr = build_gradient_magnitude(ref_clean)
        mov_repr = build_gradient_magnitude(mov_clean)
        score_map = cv2.matchTemplate(mov_repr, ref_repr, cv2.TM_CCOEFF_NORMED)
        
    elif objective_name == "signed_gradient":
        ref_repr = build_signed_gradient(ref_clean)
        mov_repr = build_signed_gradient(mov_clean)
        res_x = cv2.matchTemplate(mov_repr[..., 0], ref_repr[..., 0], cv2.TM_CCOEFF_NORMED)
        res_y = cv2.matchTemplate(mov_repr[..., 1], ref_repr[..., 1], cv2.TM_CCOEFF_NORMED)
        score_map = (res_x + res_y) / 2.0
        
    elif objective_name == "soft_threshold_mask":
        ref_repr = build_soft_threshold_mask(ref_clean, config)
        mov_repr = build_soft_threshold_mask(mov_clean, config)
        score_map = cv2.matchTemplate(mov_repr, ref_repr, cv2.TM_CCOEFF_NORMED)
        
    elif objective_name == "softmax_objectness":
        ref_repr = build_softmax_objectness(ref_clean)
        mov_repr = build_softmax_objectness(mov_clean)
        score_map = cv2.matchTemplate(mov_repr, ref_repr, cv2.TM_CCOEFF_NORMED)
        
    elif objective_name == "stacked_fusion":
        ref_repr_z = build_zscore_intensity(ref_clean)
        mov_repr_z = build_zscore_intensity(mov_clean)
        score_map_z = cv2.matchTemplate(mov_repr_z, ref_repr_z, cv2.TM_CCOEFF_NORMED)
        
        ref_repr_g = build_signed_gradient(ref_clean)
        mov_repr_g = build_signed_gradient(mov_clean)
        res_x = cv2.matchTemplate(mov_repr_g[..., 0], ref_repr_g[..., 0], cv2.TM_CCOEFF_NORMED)
        res_y = cv2.matchTemplate(mov_repr_g[..., 1], ref_repr_g[..., 1], cv2.TM_CCOEFF_NORMED)
        score_map_g = (res_x + res_y) / 2.0
        
        score_map = (score_map_z + score_map_g) / 2.0
        
    elif objective_name == "stacked_fusion_v2":
        ref_repr_z = build_zscore_intensity(ref_clean)
        mov_repr_z = build_zscore_intensity(mov_clean)
        score_map_z = cv2.matchTemplate(mov_repr_z, ref_repr_z, cv2.TM_CCOEFF_NORMED)
        
        ref_repr_g = build_signed_gradient(ref_clean)
        mov_repr_g = build_signed_gradient(mov_clean)
        res_x = cv2.matchTemplate(mov_repr_g[..., 0], ref_repr_g[..., 0], cv2.TM_CCOEFF_NORMED)
        res_y = cv2.matchTemplate(mov_repr_g[..., 1], ref_repr_g[..., 1], cv2.TM_CCOEFF_NORMED)
        score_map_g = (res_x + res_y) / 2.0
        
        ref_repr_m = build_gradient_magnitude(ref_clean)
        mov_repr_m = build_gradient_magnitude(mov_clean)
        score_map_m = cv2.matchTemplate(mov_repr_m, ref_repr_m, cv2.TM_CCOEFF_NORMED)
        
        score_map = (score_map_z + score_map_g + score_map_m) / 3.0
        
    else:
        raise ValueError(f"Unknown objective name: {objective_name}")
        
    _, max_val, _, max_loc = cv2.minMaxLoc(score_map)
    best_c, best_r = max_loc
    best_score = float(max_val)
    
    best_dx = int(xmin_ref - xmin_mov - best_c)
    best_dy = int(ymin_ref - ymin_mov - best_r)
    
    score_map_copy = score_map.copy()
    r_start = max(0, best_r - 2)
    r_end = min(score_map.shape[0], best_r + 3)
    c_start = max(0, best_c - 2)
    c_end = min(score_map.shape[1], best_c + 3)
    score_map_copy[r_start:r_end, c_start:c_end] = -1.0
    
    _, second_best_score_val, _, _ = cv2.minMaxLoc(score_map_copy)
    second_best_score = float(second_best_score_val)
    score_gap = best_score - second_best_score
    
    is_on_boundary = int(
        best_c == 0 or best_c == score_map.shape[1] - 1 or
        best_r == 0 or best_r == score_map.shape[0] - 1
    )
    
    roi_bounds = f"ref:[{ymin_ref}:{ymax_ref},{xmin_ref}:{xmax_ref}],mov:[{ymin_mov}:{ymax_mov},{xmin_mov}:{xmax_mov}]"
    
    return {
        "dx": best_dx,
        "dy": best_dy,
        "score": best_score,
        "second_best_score": second_best_score,
        "score_gap": score_gap,
        "is_best_on_search_boundary": is_on_boundary,
        "roi_bounds": roi_bounds
    }


def estimate_all_offsets_for_pair(
    ref_img: np.ndarray,
    mov_img: np.ndarray,
    cx_ref: float,
    cy_ref: float,
    cx_mov: float,
    cy_mov: float,
    objectives_to_run: list,
    config
) -> dict:
    H_ref, W_ref = ref_img.shape
    H_mov, W_mov = mov_img.shape
    
    if cx_ref is not None and cx_ref > 0 and cy_ref is not None and cy_ref > 0:
        c_x_ref = cx_ref
        c_y_ref = cy_ref
    else:
        c_x_ref = W_ref / 2.0
        c_y_ref = H_ref / 2.0
        
    use_prior = getattr(config, "USE_CENTER_OF_GRAVITY_PRIOR", True)
    has_mov_cog = cx_mov is not None and cx_mov > 0 and cy_mov is not None and cy_mov > 0
    has_ref_cog = cx_ref is not None and cx_ref > 0 and cy_ref is not None and cy_ref > 0
    
    if use_prior and has_mov_cog and has_ref_cog:
        c_x_mov = cx_mov
        c_y_mov = cy_mov
    else:
        c_x_mov = c_x_ref
        c_y_mov = c_y_ref
        
    T = getattr(config, "TEMPORAL_MATCH_TEMPLATE_SIZE", 400)
    Rx = getattr(config, "TEMPORAL_MATCH_SEARCH_RADIUS_X", 200)
    Ry = getattr(config, "TEMPORAL_MATCH_SEARCH_RADIUS_Y", 200)
    
    ymin_ref = int(round(c_y_ref)) - T // 2
    ymax_ref = ymin_ref + T
    xmin_ref = int(round(c_x_ref)) - T // 2
    xmax_ref = xmin_ref + T
    
    ymin_mov = int(round(c_y_mov)) - (T // 2 + Ry)
    ymax_mov = ymin_mov + T + 2 * Ry
    xmin_mov = int(round(c_x_mov)) - (T // 2 + Rx)
    xmax_mov = xmin_mov + T + 2 * Rx
    
    ref_crop = safe_crop_and_pad(ref_img, ymin_ref, ymax_ref, xmin_ref, xmax_ref).astype(np.float32)
    mov_crop = safe_crop_and_pad(mov_img, ymin_mov, ymax_mov, xmin_mov, xmax_mov).astype(np.float32)
    
    ref_clean = ref_crop - ref_crop.min()
    mov_clean = mov_crop - mov_crop.min()
    
    roi_bounds = f"ref:[{ymin_ref}:{ymax_ref},{xmin_ref}:{xmax_ref}],mov:[{ymin_mov}:{ymax_mov},{xmin_mov}:{xmax_mov}]"
    
    results = {}
    computed_maps = {}

    def get_score_map(obj_name):
        if obj_name in computed_maps:
            return computed_maps[obj_name]

        if obj_name == "zscore_intensity":
            ref_repr = build_zscore_intensity(ref_clean)
            mov_repr = build_zscore_intensity(mov_clean)
            score_map = cv2.matchTemplate(mov_repr, ref_repr, cv2.TM_CCOEFF_NORMED)
        elif obj_name == "gradient_magnitude":
            ref_repr = build_gradient_magnitude(ref_clean)
            mov_repr = build_gradient_magnitude(mov_clean)
            score_map = cv2.matchTemplate(mov_repr, ref_repr, cv2.TM_CCOEFF_NORMED)
        elif obj_name == "signed_gradient":
            ref_repr = build_signed_gradient(ref_clean)
            mov_repr = build_signed_gradient(mov_clean)
            res_x = cv2.matchTemplate(mov_repr[..., 0], ref_repr[..., 0], cv2.TM_CCOEFF_NORMED)
            res_y = cv2.matchTemplate(mov_repr[..., 1], ref_repr[..., 1], cv2.TM_CCOEFF_NORMED)
            score_map = (res_x + res_y) / 2.0
        elif obj_name == "soft_threshold_mask":
            ref_repr = build_soft_threshold_mask(ref_clean, config)
            mov_repr = build_soft_threshold_mask(mov_clean, config)
            score_map = cv2.matchTemplate(mov_repr, ref_repr, cv2.TM_CCOEFF_NORMED)
        elif obj_name == "softmax_objectness":
            ref_repr = build_softmax_objectness(ref_clean)
            mov_repr = build_softmax_objectness(mov_clean)
            score_map = cv2.matchTemplate(mov_repr, ref_repr, cv2.TM_CCOEFF_NORMED)
        elif obj_name == "stacked_fusion":
            score_map_z = get_score_map("zscore_intensity")
            score_map_g = get_score_map("signed_gradient")
            score_map = (score_map_z + score_map_g) / 2.0
        elif obj_name == "stacked_fusion_v2":
            score_map_z = get_score_map("zscore_intensity")
            score_map_g = get_score_map("signed_gradient")
            score_map_m = get_score_map("gradient_magnitude")
            score_map = (score_map_z + score_map_g + score_map_m) / 3.0
        else:
            raise ValueError(f"Unknown objective name: {obj_name}")

        computed_maps[obj_name] = score_map
        return score_map

    for objective_name in objectives_to_run:
        score_map = get_score_map(objective_name)
            
        _, max_val, _, max_loc = cv2.minMaxLoc(score_map)
        best_c, best_r = max_loc
        best_score = float(max_val)
        
        best_dx = int(xmin_ref - xmin_mov - best_c)
        best_dy = int(ymin_ref - ymin_mov - best_r)
        
        score_map_copy = score_map.copy()
        r_start = max(0, best_r - 2)
        r_end = min(score_map.shape[0], best_r + 3)
        c_start = max(0, best_c - 2)
        c_end = min(score_map.shape[1], best_c + 3)
        score_map_copy[r_start:r_end, c_start:c_end] = -1.0
        
        _, second_best_score_val, _, _ = cv2.minMaxLoc(score_map_copy)
        second_best_score = float(second_best_score_val)
        score_gap = best_score - second_best_score
        
        is_on_boundary = int(
            best_c == 0 or best_c == score_map.shape[1] - 1 or
            best_r == 0 or best_r == score_map.shape[0] - 1
        )
        
        results[objective_name] = {
            "dx": best_dx,
            "dy": best_dy,
            "score": best_score,
            "second_best_score": second_best_score,
            "score_gap": score_gap,
            "is_best_on_search_boundary": is_on_boundary,
            "roi_bounds": roi_bounds
        }
        
    return results
```

### 2. `pipeline.py` Temporal Registration & Export Functions
```python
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
    
    # Get all target images in order
    records = cache.get_images(filters.FILTER_STABILIZATION_SET)
    if not records:
        print("No target images found for temporal registration.")
        if stages.STAGES["temporal_registration"].is_valid(cache.DB_PATH):
            stages.mark_stage_complete(cache.DB_PATH, "temporal_registration")
        return
        
    print(f"\n[Stage] Starting Temporal Registration on {len(records)} images...")
    
    # Objectives to run
    objectives_to_run = [
        "zscore_intensity",
        "gradient_magnitude",
        "signed_gradient",
        "soft_threshold_mask",
        "softmax_objectness",
        "stacked_fusion",
        "stacked_fusion_v2"
    ]
    
    # Pre-load all available offsets to see what we need to compute
    existing_offsets = cache.get_existing_temporal_offsets()
    
    batch_results = []
    
    for i in tqdm(range(1, len(records)), desc="Estimating Temporal Offsets"):
        ref_row = records[i - 1]
        mov_row = records[i]
        ref_id = ref_row['img_member']
        mov_id = mov_row['img_member']
        
        # Check which objectives are missing
        missing_objectives = []
        for obj in objectives_to_run:
            if (ref_id, mov_id, obj) not in existing_offsets:
                missing_objectives.append(obj)
                
        if not missing_objectives:
            continue
            
        pkl_path_ref = ref_row['pickle_path']
        pkl_path_mov = mov_row['pickle_path']
        
        if not pkl_path_ref or not pkl_path_mov or not os.path.exists(pkl_path_ref) or not os.path.exists(pkl_path_mov):
            continue
            
        with open(pkl_path_ref, "rb") as f:
            ref_img = pickle.load(f).astype(np.float32)
        with open(pkl_path_mov, "rb") as f:
            mov_img = pickle.load(f).astype(np.float32)
            
        cx_ref = ref_row['cog_x']
        cy_ref = ref_row['cog_y']
        cx_mov = mov_row['cog_x']
        cy_mov = mov_row['cog_y']
        
        if cx_ref is not None and cy_ref is not None and cx_mov is not None and cy_mov is not None:
            try:
                offsets = estimate_all_offsets_for_pair(
                    ref_img, mov_img,
                    cx_ref, cy_ref,
                    cx_mov, cy_mov,
                    missing_objectives,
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
                print(f"Failed to match {ref_id} -> {mov_id} for objectives {missing_objectives}: {e}")
                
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
    import numpy as np
    import os

    output_dir = cache.DB_PATH.parent / f"temporal_stabilized_images_{objective_name}"
    output_dir.mkdir(parents=True, exist_ok=True)
    print(f"\n[Export Temporal] Writing stabilized images to {output_dir}...")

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
        print("No target images found to export temporal offsets.")
        return

    # Load computed temporal registration offsets
    offsets_list = cache.get_temporal_offsets_for_objective(objective_name)
    offsets_map = {}
    for row in offsets_list:
        offsets_map[f"{row['frame_n_id']}::{row['frame_n_plus_1_id']}"] = (row['dx'], row['dy'])

    # Accumulate offsets relative to the first frame
    acc_dx, acc_dy = 0, 0
    accumulated_offsets = {}
    
    first_id = records[0]['img_member']
    accumulated_offsets[first_id] = (0, 0)
    
    for i in range(1, len(records)):
        ref_id = records[i - 1]['img_member']
        mov_id = records[i]['img_member']
        pair_key = f"{ref_id}::{mov_id}"
        
        if pair_key in offsets_map:
            dx, dy = offsets_map[pair_key]
            acc_dx += dx
            acc_dy += dy
        accumulated_offsets[mov_id] = (acc_dx, acc_dy)

    for index, row in enumerate(tqdm(records, desc="Exporting Temporal JPGs")):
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

        # Calculate coordinates using accumulated offsets
        img_id = row['img_member']
        dx_acc, dy_acc = accumulated_offsets.get(img_id, (0, 0))
        
        # Center of the crop (using accumulated shifts relative to first frame center of gravity)
        first_cog_x = records[0]['cog_x']
        first_cog_y = records[0]['cog_y']
        
        if first_cog_x is not None and first_cog_y is not None:
            cx = first_cog_x - dx_acc
            cy = first_cog_y - dy_acc
        else:
            cx = W // 2 - dx_acc
            cy = H // 2 - dy_acc

        offset_x = int(new_W // 2 - cx)
        offset_y = int(new_H // 2 - cy)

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
