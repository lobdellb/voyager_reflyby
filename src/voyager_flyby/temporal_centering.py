import os
import pickle
import numpy as np
import cv2
from pathlib import Path
from tqdm import tqdm
from voyager_flyby import cache, filters
import json

def extract_crop(image, cx, cy, crop_width):
    """
    Extracts a square crop of size (crop_width, crop_width) centered at (cx, cy).
    Pads with 0s if the crop goes out of bounds.
    """
    H, W = image.shape
    half = crop_width // 2
    
    cx_int = int(round(cx))
    cy_int = int(round(cy))
    
    x_min = cx_int - half
    x_max = cx_int - half + crop_width
    y_min = cy_int - half
    y_max = cy_int - half + crop_width
    
    src_x_min = max(0, x_min)
    src_x_max = min(W, x_max)
    src_y_min = max(0, y_min)
    src_y_max = min(H, y_max)
    
    dst_x_min = max(0, -x_min)
    dst_x_max = dst_x_min + (src_x_max - src_x_min)
    dst_y_min = max(0, -y_min)
    dst_y_max = dst_y_min + (src_y_max - src_y_min)
    
    crop = np.zeros((crop_width, crop_width), dtype=image.dtype)
    
    if src_x_max > src_x_min and src_y_max > src_y_min:
        crop[dst_y_min:dst_y_max, dst_x_min:dst_x_max] = image[src_y_min:src_y_max, src_x_min:src_x_max]
        
    return crop

def build_soft_mask(crop_width, saturn_radius):
    """
    Builds a soft circular mask tapering out to 2 * saturn_radius.
    This limits phase correlation mostly to Saturn and its rings.
    """
    y, x = np.ogrid[:crop_width, :crop_width]
    cx, cy = crop_width / 2.0, crop_width / 2.0
    r = np.sqrt((x - cx)**2 + (y - cy)**2)
    
    from voyager_flyby import config
    inner_r = config.TEMPORAL_MASK_INNER_FACTOR * saturn_radius
    outer_r = config.TEMPORAL_MASK_OUTER_FACTOR * saturn_radius
    
    if outer_r <= inner_r:
        outer_r = inner_r + 1
        
    mask = np.ones((crop_width, crop_width), dtype=np.float32)
    mask[r > inner_r] = 1.0 - (r[r > inner_r] - inner_r) / (outer_r - inner_r)
    mask[r > outer_r] = 0.0
    
    hanning_1d = np.hanning(crop_width)
    hanning_2d = np.outer(hanning_1d, hanning_1d)
    
    final_mask = mask * hanning_2d
    return final_mask

def preprocess_crop(crop, mask, black_point=None, white_point=None):
    """
    Prepares a crop for phase correlation.
    If black_point and white_point are valid, applies the pipeline's calibrated linear stretch.
    Otherwise falls back to per-crop median/robust-range normalization.
    """
    crop_f = crop.astype(np.float32)

    use_calibrated = (
        black_point is not None and white_point is not None
        and white_point > black_point
        and black_point >= 0
    )

    if use_calibrated:
        scale = max(float(white_point) - float(black_point), 1e-6)
        crop_f = np.clip((crop_f - float(black_point)) / scale, 0.0, 1.0)
    else:
        valid_pixels = crop_f[mask > 0]
        if len(valid_pixels) > 0:
            median_val = np.median(valid_pixels)
            p5, p95 = np.percentile(valid_pixels, (5, 95))
            scale = max(p95 - p5, 1.0)
        else:
            median_val = 0.0
            scale = 1.0
        crop_f = (crop_f - median_val) / scale

    crop_f = crop_f * mask
    return crop_f

def run_temporal_stabilization_stage(diagnostics_dir="data/temporal_diagnostics"):
    """
    Main sequence runner for temporal stabilization.
    
    # NOTE: Partial re-runs are not supported. This function processes only images returned by
    # FILTER_TEMPORAL_CENTERING (unprocessed or dirty). Non-dirty images do not contribute to
    # the rolling buffer, so a partial re-run will produce different results than a full one.
    # Always mark the entire stage dirty before re-running:
    #   uv run inv mark-dirty --stage analyze-temporal-stabilization
    """
    os.makedirs(diagnostics_dir, exist_ok=True)
    records = cache.get_images(filters.FILTER_TEMPORAL_CENTERING, order_by="ORDER BY m.START_TIME ASC")
    
    if not records:
        print("No images to run temporal stabilization on.")
        return
        
    print(f"\n[Stage] Running Temporal Stabilization on {len(records)} sequenced target images...")
    
    from voyager_flyby import config
    K = config.TEMPORAL_ROLLING_BUFFER_SIZE # Rolling buffer size
    rolling_buffer = []
    results_for_json = []



    for idx, row in enumerate(tqdm(records, desc="Temporal Stabilization")):
        img_member = row['img_member']
        pkl_path = row['pickle_path']
        cx = row['revised_saturn_center_x']
        cy = row['revised_saturn_center_y']
        r = row['revised_saturn_radius']
        bp = row['norm_black_point']
        wp = row['norm_white_point']
        
        if not pkl_path or not os.path.exists(pkl_path):
            continue
            
        with open(pkl_path, "rb") as f:
            arr = pickle.load(f)
            
        if cx is None or cy is None or r is None or r <= 0:
            continue
            
        crop_width = int(config.TEMPORAL_CROP_WIDTH_FACTOR * r)
        if crop_width % 2 != 0:
            crop_width += 1
            
        mask = build_soft_mask(crop_width, r)
            
        raw_crop = extract_crop(arr, cx, cy, crop_width)
        prep_raw_crop = preprocess_crop(raw_crop, mask, black_point=bp, white_point=wp)
        
        if len(rolling_buffer) == 0:
            shift_x, shift_y = 0.0, 0.0
            score = 1.0
            accepted = True
            
            # Since this is the first valid frame, we want to skip refinement and just accept it as anchor.
        else:
            weights = np.linspace(0.5, 1.0, len(rolling_buffer))
            weights = weights / weights.sum()
            
            ref_crop = np.zeros_like(prep_raw_crop)
            target_shape = prep_raw_crop.shape # (H, W)
            for i, c in enumerate(rolling_buffer):
                if c.shape != target_shape:
                    c = cv2.resize(c, (target_shape[1], target_shape[0]), interpolation=cv2.INTER_LINEAR)
                ref_crop += c * weights[i]
                
            shift, response = cv2.phaseCorrelate(ref_crop, prep_raw_crop)
            shift_x, shift_y = shift
            score = response
            
            max_total_shift_px = config.TEMPORAL_MAX_SHIFT_PX # too big, but we'll bring it in eventually
            total_shift = np.sqrt(shift_x**2 + shift_y**2)
            
            if total_shift <= max_total_shift_px and score > config.TEMPORAL_MIN_SCORE:
                accepted = True
            else:
                accepted = False

        if accepted:
            refined_cx = cx + shift_x
            refined_cy = cy + shift_y
            applied_dx = shift_x
            applied_dy = shift_y
        else:
            refined_cx = cx
            refined_cy = cy
            applied_dx = 0.0
            applied_dy = 0.0
            
        cache.update_image_analysis_fields(
            img_member,
            temporal_center_x=refined_cx,
            temporal_center_y=refined_cy,
            temporal_dx=applied_dx,
            temporal_dy=applied_dy,
            temporal_score=float(score),
            temporal_accepted=int(accepted),
            dirty_temporal_stabilization=0,
            dirty_temporal_normalization=1 if accepted else 0,
        )
        
        if accepted:
            stabilized_crop = extract_crop(arr, refined_cx, refined_cy, crop_width)
            stabilized_prep = preprocess_crop(stabilized_crop, mask, black_point=bp, white_point=wp)
            rolling_buffer.append(stabilized_prep)
            if len(rolling_buffer) > K:
                rolling_buffer.pop(0)

        results_for_json.append({
            "img_member": img_member,
            "frame_idx": idx,
            "coarse_cx": cx,
            "coarse_cy": cy,
            "refined_cx": refined_cx,
            "refined_cy": refined_cy,
            "dx": applied_dx,
            "dy": applied_dy,
            "shift_x": float(shift_x),
            "shift_y": float(shift_y),
            "score": float(score),
            "accepted": accepted
        })

    if results_for_json:
        json_path = os.path.join(diagnostics_dir, "temporal_trajectory.json")
        with open(json_path, "w") as f:
            json.dump(results_for_json, f, indent=2)

        try:
            import matplotlib.pyplot as plt
            x_vals = [r['frame_idx'] for r in results_for_json]
            cx_vals = [r['coarse_cx'] for r in results_for_json]
            rx_vals = [r['refined_cx'] for r in results_for_json]
            dx_vals = [r['dx'] for r in results_for_json]
            
            plt.figure(figsize=(12, 6))
            plt.subplot(2, 1, 1)
            plt.plot(x_vals, cx_vals, label="Coarse X", alpha=0.5)
            plt.plot(x_vals, rx_vals, label="Refined X", alpha=0.8)
            plt.legend()
            plt.title("X Center Trajectory")
            
            plt.subplot(2, 1, 2)
            plt.plot(x_vals, dx_vals, label="dx applied")
            plt.axhline(0, color='r', linestyle='--')
            plt.legend()
            plt.title("X Correction (dx)")
            
            plt.tight_layout()
            plt.savefig(os.path.join(diagnostics_dir, "trajectory_plot.png"))
            plt.close()
            
        except Exception as e:
            print(f"Failed to generate diagnostic plots: {e}")
