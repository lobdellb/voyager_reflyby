import numpy as np
import cv2

def safe_crop_and_pad(img, ymin, ymax, xmin, xmax, pad_val=0.0):
    """Crops an image with the specified coordinates.
    If coordinates go out of bounds, pads with pad_val.
    """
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
        # Return fully padded array if crop is completely outside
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
    """Z-scores the raw intensity values."""
    mean = np.mean(img)
    std = np.std(img)
    return (img - mean) / (std + eps)


def build_gradient_magnitude(img, eps=1e-8):
    """Computes Z-scored gradient magnitude."""
    img_32 = img.astype(np.float32)
    gx = cv2.Sobel(img_32, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(img_32, cv2.CV_32F, 0, 1, ksize=3)
    G = np.sqrt(gx**2 + gy**2)
    mean = np.mean(G)
    std = np.std(G)
    return (G - mean) / (std + eps)


def build_signed_gradient(img, eps=1e-8):
    """Computes independent Z-scored Gx and Gy components."""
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
    """Computes a soft threshold sigmoid mask and Z-scores it."""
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
    """Optional variant: computes image softmax normalized and Z-scored."""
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
    """Finds the best (dx, dy) alignment offset using the specified objective function."""
    H_ref, W_ref = ref_img.shape
    H_mov, W_mov = mov_img.shape
    
    # Reference frame center (fall back to image center if COG unavailable)
    if cx_ref is not None and cx_ref > 0 and cy_ref is not None and cy_ref > 0:
        c_x_ref = cx_ref
        c_y_ref = cy_ref
    else:
        c_x_ref = W_ref / 2.0
        c_y_ref = H_ref / 2.0
        
    # Moving frame center (fall back to ref coordinates if COG prior disabled/unavailable)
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
    
    # Reference template boundaries
    ymin_ref = int(round(c_y_ref)) - T // 2
    ymax_ref = ymin_ref + T
    xmin_ref = int(round(c_x_ref)) - T // 2
    xmax_ref = xmin_ref + T
    
    # Moving search window boundaries (enlarged by Rx, Ry)
    ymin_mov = int(round(c_y_mov)) - (T // 2 + Ry)
    ymax_mov = ymin_mov + T + 2 * Ry
    xmin_mov = int(round(c_x_mov)) - (T // 2 + Rx)
    xmax_mov = xmin_mov + T + 2 * Rx
    
    # Crop reference template & moving search window (cast to float32 immediately)
    ref_crop = safe_crop_and_pad(ref_img, ymin_ref, ymax_ref, xmin_ref, xmax_ref).astype(np.float32)
    mov_crop = safe_crop_and_pad(mov_img, ymin_mov, ymax_mov, xmin_mov, xmax_mov).astype(np.float32)
    
    # Translate so minimum pixel value is 0 (nonnegative requirement)
    ref_clean = ref_crop - ref_crop.min()
    mov_clean = mov_crop - mov_crop.min()
    
    # Generate objective representations and compute matching maps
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
        
    # Find the peak translation
    _, max_val, _, max_loc = cv2.minMaxLoc(score_map)
    best_c, best_r = max_loc
    best_score = float(max_val)
    
    # Calculate best dx and dy alignment offsets
    best_dx = int(xmin_ref - xmin_mov - best_c)
    best_dy = int(ymin_ref - ymin_mov - best_r)
    
    # Exclude 5x5 region around best_loc to find the second-best score
    score_map_copy = score_map.copy()
    r_start = max(0, best_r - 2)
    r_end = min(score_map.shape[0], best_r + 3)
    c_start = max(0, best_c - 2)
    c_end = min(score_map.shape[1], best_c + 3)
    score_map_copy[r_start:r_end, c_start:c_end] = -1.0
    
    _, second_best_score_val, _, _ = cv2.minMaxLoc(score_map_copy)
    second_best_score = float(second_best_score_val)
    score_gap = best_score - second_best_score
    
    # Check if the peak lies on the search boundary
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
    """Finds the best (dx, dy) alignment offsets using the specified objective functions,
    cropping the images exactly once.
    """
    H_ref, W_ref = ref_img.shape
    H_mov, W_mov = mov_img.shape
    
    # Reference frame center (fall back to image center if COG unavailable)
    if cx_ref is not None and cx_ref > 0 and cy_ref is not None and cy_ref > 0:
        c_x_ref = cx_ref
        c_y_ref = cy_ref
    else:
        c_x_ref = W_ref / 2.0
        c_y_ref = H_ref / 2.0
        
    # Moving frame center (fall back to ref coordinates if COG prior disabled/unavailable)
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
    
    # Reference template boundaries
    ymin_ref = int(round(c_y_ref)) - T // 2
    ymax_ref = ymin_ref + T
    xmin_ref = int(round(c_x_ref)) - T // 2
    xmax_ref = xmin_ref + T
    
    # Moving search window boundaries (enlarged by Rx, Ry)
    ymin_mov = int(round(c_y_mov)) - (T // 2 + Ry)
    ymax_mov = ymin_mov + T + 2 * Ry
    xmin_mov = int(round(c_x_mov)) - (T // 2 + Rx)
    xmax_mov = xmin_mov + T + 2 * Rx
    
    # Crop reference template & moving search window (cast to float32 immediately)
    ref_crop = safe_crop_and_pad(ref_img, ymin_ref, ymax_ref, xmin_ref, xmax_ref).astype(np.float32)
    mov_crop = safe_crop_and_pad(mov_img, ymin_mov, ymax_mov, xmin_mov, xmax_mov).astype(np.float32)
    
    # Translate so minimum pixel value is 0 (nonnegative requirement)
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
            
        # Find the peak translation
        _, max_val, _, max_loc = cv2.minMaxLoc(score_map)
        best_c, best_r = max_loc
        best_score = float(max_val)
        
        # Calculate best dx and dy alignment offsets
        best_dx = int(xmin_ref - xmin_mov - best_c)
        best_dy = int(ymin_ref - ymin_mov - best_r)
        
        # Exclude 5x5 region around best_loc to find the second-best score
        score_map_copy = score_map.copy()
        r_start = max(0, best_r - 2)
        r_end = min(score_map.shape[0], best_r + 3)
        c_start = max(0, best_c - 2)
        c_end = min(score_map.shape[1], best_c + 3)
        score_map_copy[r_start:r_end, c_start:c_end] = -1.0
        
        _, second_best_score_val, _, _ = cv2.minMaxLoc(score_map_copy)
        second_best_score = float(second_best_score_val)
        score_gap = best_score - second_best_score
        
        # Check if the peak lies on the search boundary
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

