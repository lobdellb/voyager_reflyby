"""
Legacy Radius Model & Revised Centering Reference

This module preserves the `analyze_target_images_centering_revised` function, which was 
extracted from the git history (specifically the commit prior to `f73efda`).

### Historical Context
Originally, the pipeline used a two-pass Hough transform approach for centering:
1. An unconstrained pass (`analyze_target_images_centering`) gathered a noisy dataset of Saturn's radius.
2. This data was used to fit a temporal model of Saturn's size: `R(t) = A / sqrt((t - t0)^2 + B) + C`.
3. The function below (`analyze_target_images_centering_revised`) was the second pass. It used that
   temporal model to calculate a tight `predicted_r` for each frame, which then heavily constrained 
   the `minRadius` and `maxRadius` parameters of `cv2.HoughCircles` for a more accurate fit. It also
   scaled the predicted radius down for Wide Angle camera shots.

### Current Status
This function is currently inactive. In recent refactors, the pipeline shifted towards 
Center of Gravity (COG) and Phase Correlation methods for stabilization, and this revised Hough
approach (along with its associated database columns and config variables) was removed.

It is preserved here for reference or future reuse. Note that attempting to run it directly 
will fail because the `revised_*` database columns, `cache` functions, and specific `config` 
variables it relies on are no longer present in the active schema.
"""

import os
import pickle
import numpy as np
import cv2
from datetime import datetime, timezone
from tqdm import tqdm

# Note: The following imports would need to be resolved to the current project structure if reactivated.
# from voyager_flyby import cache, config, filters
# from voyager_flyby.pipeline import _parse_pvl_date


def predict_saturn_radius(obs_date: datetime, baseline_date: datetime, 
                          A: float, t0_days: float, B: float, C: float) -> float:
    """
    Utility mathematical function extracted from the legacy revised centering logic.
    Predicts the radius of Saturn based on the observation date.
    
    Model: R(t) = A / sqrt((t - t0)^2 + B) + C
    """
    if obs_date.tzinfo is None:
        obs_date = obs_date.replace(tzinfo=timezone.utc)
    t_days = (obs_date - baseline_date).total_seconds() / 86400.0
    
    predicted_r = A / np.sqrt((t_days - t0_days)**2 + B) + C
    return max(20.0, float(predicted_r))


def analyze_target_images_centering_revised():
    """
    Stage 2.6: Run Hough Circle Transform but constrain radius based on learned parameters.
    See src/analysis/analyze_radius.py and generated radius_vs_time.png.
    
    (Preserved from Git history)
    """
    # records = cache.get_images(filters.FILTER_UNPROCESSED_REVISED_CENTERING)
    records = [] # Stubbed to prevent execution errors
    
    if not records:
        print("No new images to analyze for revised centering.")
        return
        
    print(f"\n[Stage 2.6] Analyzing {len(records)} images for revised centering...")
    
    # from voyager_flyby import config

    # Model: R(t) = A / sqrt((t - t0)^2 + B) + C
    # The below variables were previously stored in config.py
    A = 6032.80 # config.RADIUS_MODEL_A
    t0_days = 81.48 # config.RADIUS_MODEL_T0_DAYS
    B = 24.86 # config.RADIUS_MODEL_B
    C = -6.59 # config.RADIUS_MODEL_C
    baseline_date = datetime(1980, 8, 23, tzinfo=timezone.utc) # config.RADIUS_MODEL_BASELINE_DATE

    for row in tqdm(records, desc="Revised Centering"):
        pkl_path = row['pickle_path']
        if not pkl_path or not os.path.exists(pkl_path):
            continue

        t_days = 0.0
        # obs_date = _parse_pvl_date(row['START_TIME'])
        obs_date = None
        if obs_date is not None:
            if obs_date.tzinfo is None:
                obs_date = obs_date.replace(tzinfo=timezone.utc)
            t_days = (obs_date - baseline_date).total_seconds() / 86400.0
                
        predicted_r = A / np.sqrt((t_days - t0_days)**2 + B) + C
        predicted_r = max(20.0, float(predicted_r))
        
        instrument_str = str(row['instrument_name']).upper() if 'instrument_name' in row.keys() else ""
        if "WIDE ANGLE" in instrument_str:
            # ISS Wide Angle Camera focal length is 200mm, Narrow Angle is 1500mm
            # The planet appears approximately 7.5x smaller
            # predicted_r = predicted_r / ( config.CAMERA_WIDE_ANGLE_SCALE / config.CAMERA_NARROW_ANGLE_SCALE )
            predicted_r = predicted_r / 7.5
        
        # min_radius = max(10, int(predicted_r - config.HOUGH_REVISED_RADIUS_PADDING))
        # max_radius = int(predicted_r + config.HOUGH_REVISED_RADIUS_PADDING)
        min_radius = max(10, int(predicted_r - 50))
        max_radius = int(predicted_r + 50)
        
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
        
        circles = cv2.HoughCircles(
            img_blurred, 
            cv2.HOUGH_GRADIENT, 
            dp=1.2, # config.HOUGH_REVISED_DP, 
            minDist=100, # config.HOUGH_REVISED_MIN_DIST, 
            param1=50, # config.HOUGH_REVISED_PARAM1, 
            param2=30, # config.HOUGH_REVISED_PARAM2, 
            minRadius=min_radius, 
            maxRadius=max_radius
        )
        
        if circles is not None:
            circles = np.float32(circles[0])
            best_circle = circles[0]
            n = len(circles)
            if n > 1:
                radius_std = float(np.std(circles[:, 2]))
                mean_cx = float(np.mean(circles[:, 0]))
                mean_cy = float(np.mean(circles[:, 1]))
                dists = np.sqrt((circles[:, 0] - mean_cx)**2 + (circles[:, 1] - mean_cy)**2)
                location_std = float(np.std(dists))
            else:
                radius_std = None
                location_std = None
            
            # Legacy cache update (currently commented out)
            '''
            cache.update_image_analysis_fields(
                row['img_member'],
                revised_saturn_center_x=float(best_circle[0]),
                revised_saturn_center_y=float(best_circle[1]),
                revised_saturn_radius=float(best_circle[2]),
                hough_circle_count=n,
                hough_radius_std=radius_std,
                hough_location_std=location_std,
                dirty_centering_revised=0, dirty_histograms=1, dirty_normalization=1, dirty_temporal_stabilization=1
            )
            '''
        else:
            # Legacy cache update (currently commented out)
            '''
            cache.update_image_analysis_fields(
                row['img_member'],
                revised_saturn_center_x=-1.0,
                revised_saturn_center_y=-1.0,
                revised_saturn_radius=-1.0,
                hough_circle_count=0,
                hough_radius_std=None,
                hough_location_std=None,
                dirty_centering_revised=0, dirty_histograms=1, dirty_normalization=1, dirty_temporal_stabilization=1
            )
            '''
