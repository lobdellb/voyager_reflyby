import numpy as np
import pickle
import os
from pathlib import Path
from PIL import Image, ImageDraw
import cv2

from voyager_flyby import config
# Threshold scaling factors
K_SENSITIVE = config.FLAW_K_SENSITIVE
K_STRICT = config.FLAW_K_STRICT

def mad(arr, axis=None, keepdims=False):
    """Robust spread estimator."""
    med = np.nanmedian(arr, axis=axis, keepdims=True)
    m = np.nanmedian(np.abs(arr - med), axis=axis, keepdims=keepdims)
    return m

def valid_saturn_geometry(cx, cy, r, shape):
    """Checks if the saturn center and radius are valid and within the image bounds."""
    if cx is None or cy is None or r is None:
        return False
    if cx < 0 or cy < 0 or r <= 0:
        return False
    # Validate it's reasonable
    if r < 10 or r > shape[0] * 2:
        return False
    return True

def make_padded_saturn_mask(shape, cx, cy, r, scale=None):
    """Creates a boolean mask for the padded Saturn region."""
    scale = scale if scale is not None else config.FLAW_MASK_SCALE
    pad_r = r * scale
    y, x = np.ogrid[:shape[0], :shape[1]]
    dist_sq = (x - cx)**2 + (y - cy)**2
    return dist_sq <= pad_r**2

def extract_frame_metrics(img, saturn_geom=None):
    """
    Computes all raw metrics for a single frame.
    saturn_geom: (cx, cy, r)
    """
    eps = 1e-9
    metrics = {}
    
    # Needs to be float for calculations
    img_f = img.astype(float)
    
    # row mean profile and diffs
    row_mean = np.mean(img_f, axis=1)
    row_diff = np.abs(np.diff(row_mean))
    
    metrics['row_mean'] = row_mean.tolist()
    metrics['row_diff'] = row_diff.tolist()
    metrics['row_jump_max'] = float(np.max(row_diff)) if len(row_diff) > 0 else 0.0
    
    p1, p99 = np.percentile(img_f, [1, 99])
    metrics['robust_range'] = float(p99 - p1)
    metrics['global_std'] = float(np.std(img_f))
    
    # Adjust thresholds based on 16-bit typical scaled data or 8-bit?
    # Our data is typically 0-255 *if* we 8-bit scale it, but `img` here is the raw 16-bit data.
    # Ah, wait! The spec says "high_clip_threshold = 250", which implies 8-bit.
    # In Voyager, the raw data from VICAR can be up to 16-bit (or 8-bit). 
    # Let's normalize to 8-bit or just check max value. Actually, vicar data is often natively 8-bit (0-255)
    # in the 16-bit arrays. I will use 250, 2, 220 as requested.
    
    metrics['high_clip_frac'] = float(np.mean(img_f >= config.FLAW_HIGH_CLIP))
    metrics['low_clip_frac'] = float(np.mean(img_f <= config.FLAW_LOW_CLIP))
    metrics['bright_frac'] = float(np.mean(img_f >= config.FLAW_BRIGHT))
    
    if saturn_geom:
        cx, cy, r = saturn_geom
        if valid_saturn_geometry(cx, cy, r, img.shape):
            saturn_mask = make_padded_saturn_mask(img.shape, cx, cy, r, scale=2.5)
            background_mask = ~saturn_mask
            
            if np.any(background_mask):
                metrics['background_bright_frac'] = float(np.mean(img_f[background_mask] >= config.FLAW_BRIGHT))
            else:
                metrics['background_bright_frac'] = None
                
            if np.any(saturn_mask):
                sp1, sp99 = np.percentile(img_f[saturn_mask], [1, 99])
                metrics['saturn_robust_range'] = float(sp99 - sp1)
            else:
                metrics['saturn_robust_range'] = None
        else:
            metrics['background_bright_frac'] = None
            metrics['saturn_robust_range'] = None
    else:
        metrics['background_bright_frac'] = None
        metrics['saturn_robust_range'] = None
        
    return metrics

def calibrate_baseline(good_frame_arrays):
    """
    Computes robust baseline statistics from a list of good frame 2D numpy arrays.
    Returns a dictionary of baseline parameters.
    """
    all_row_means = []
    all_row_diffs = []
    all_jump_maxes = []
    all_robust_ranges = []
    all_global_stds = []
    all_bright_fracs = []
    all_bg_bright_fracs = []
    
    print("Extracting metrics for calibration...")
    for img in good_frame_arrays:
        m = extract_frame_metrics(img, saturn_geom=None)  
        # We might not have saturn_geom for all calibration frames, so fallback to global metrics if not passed
        all_row_means.append(m['row_mean'])
        all_row_diffs.extend(m['row_diff'])
        all_jump_maxes.append(m['row_jump_max'])
        all_robust_ranges.append(m['robust_range'])
        all_global_stds.append(m['global_std'])
        all_bright_fracs.append(m['bright_frac'])
        
    # Elementwise stats
    rm_arr = np.array(all_row_means)
    row_mean_median = np.nanmedian(rm_arr, axis=0)
    row_mean_mad = mad(rm_arr, axis=0)
    
    rd_arr = np.array(all_row_diffs)
    row_diff_median = float(np.nanmedian(rd_arr))
    row_diff_mad = float(mad(rd_arr))
    
    baseline = {
        'row_mean_median': row_mean_median.tolist(),
        'row_mean_mad': row_mean_mad.tolist(),
        'row_diff_median': row_diff_median,
        'row_diff_mad': row_diff_mad,
        
        # jump threshold
        'jump_threshold': row_diff_median + K_SENSITIVE * (row_diff_mad + 1e-6),
        
        'global_std_median': float(np.nanmedian(all_global_stds)),
        'global_std_mad': float(mad(all_global_stds)),
        'robust_range_median': float(np.nanmedian(all_robust_ranges)),
        'robust_range_mad': float(mad(all_robust_ranges)),
        'bright_frac_median': float(np.nanmedian(all_bright_fracs)),
        'bright_frac_mad': float(mad(all_bright_fracs))
    }
    
    # Calculate thresholds based on the baseline
    baseline['thresholds'] = {
        'row_structure_z': K_STRICT,
        'row_jump_max': baseline['jump_threshold'] * 2.0,  # Just an example scalar
        'row_jump_count': 10, # count threshold
        'global_std_low': max(0.0, baseline['global_std_median'] - K_STRICT * baseline['global_std_mad']),
        'robust_range_low': max(0.0, baseline['robust_range_median'] - K_STRICT * baseline['robust_range_mad']),
        'bright_frac_high': min(1.0, baseline['bright_frac_median'] + K_STRICT * baseline['bright_frac_mad']),
        # Start background bright high slightly tolerant
        'background_bright_frac_high': 0.05 
    }
    
    return baseline

def detect_flaws(img, baseline, saturn_geom=None):
    """
    Evaluates an image against the baseline and returns:
    (label, reasons, full_metrics)
    """
    eps = 1e-6
    m = extract_frame_metrics(img, saturn_geom)
    
    bm_median = np.array(baseline['row_mean_median'])
    bm_mad = np.array(baseline['row_mean_mad'])
    
    row_mean = np.array(m['row_mean'])
    
    # Pad or truncate if dimensions differ (unlikely but possible)
    min_len = min(len(row_mean), len(bm_median))
    r_mean_part = row_mean[:min_len]
    bm_median_part = bm_median[:min_len]
    bm_mad_part = bm_mad[:min_len]
    
    row_structure_z = float(np.mean(np.abs(r_mean_part - bm_median_part) / (bm_mad_part + eps)))
    m['row_structure_z'] = row_structure_z
    
    row_diff = np.array(m['row_diff'])
    row_jump_count = int(np.sum(row_diff > baseline['jump_threshold']))
    m['row_jump_count'] = row_jump_count
    
    reasons = []
    t = baseline['thresholds']
    
    if row_structure_z > t['row_structure_z']:
        reasons.append("row_structure_violation")
        
    if m['row_jump_max'] > t['row_jump_max']:
        reasons.append("horizontal_jump")
        
    if row_jump_count > t['row_jump_count']:
        reasons.append("too_many_row_jumps")
        
    if m['global_std'] < t['global_std_low'] or m['robust_range'] < t['robust_range_low']:
        reasons.append("flat_frame")
        
    if m['bright_frac'] > t['bright_frac_high']:
        reasons.append("global_bright_noise")
        
    if m.get('background_bright_frac') is not None and m['background_bright_frac'] > t['background_bright_frac_high']:
        reasons.append("background_bright_noise")
        
    label = "bad" if reasons else "good"
    return label, reasons, m

def render_labeled_frame(img, label, reasons, out_path: Path):
    """
    Renders an 8-bit visual representation overlaid with a 50px high banner containing the label.
    """
    # 8-bit normalization for display
    sample = img[::10, ::10]
    p1, p99 = np.percentile(sample, (1, 99))
    if p99 > p1:
        arr_adj = np.clip(img.astype(float), p1, p99)
        arr_adj = (arr_adj - p1) / (p99 - p1) * 255.0
    else:
        arr_adj = img.copy()
        
    img_8bit = arr_adj.astype(np.uint8)
    pil_img = Image.fromarray(img_8bit).convert("RGB")
    
    draw = ImageDraw.Draw(pil_img)
    W, H = pil_img.size
    
    banner_height = 50
    color = "green" if label == "good" else "red"
    draw.rectangle([0, H - banner_height, W, H], fill=color)
    
    text = f"{label.upper()} "
    if reasons:
        text += f"- {reasons[0]}"
        
    # use default font 
    draw.text((10, H - banner_height + 15), text, fill="white")
    
    out_path.parent.mkdir(parents=True, exist_ok=True)
    pil_img.save(out_path)
    return str(out_path)
