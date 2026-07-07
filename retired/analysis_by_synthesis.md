# Retired Feature: Analysis by Synthesis (3D Fitting)

This document archives the retired Analysis by Synthesis (3D parametric fitting) feature.

## Feature Description & Mechanics
The Analysis by Synthesis stage optimized a parameterized 3D physical model of Saturn and its rings to match the raw pixels of each frame:
1. **Geometric Renderer**:
   - Projected a sphere (Saturn body) and a flat annulus (rings) using an 11-parameter state vector.
   - Rendered Lambertian sphere shading with ring-on-sphere and sphere-on-ring shadowing.
2. **Objective Loss Function**:
   - Combined Zero-Normalized Cross Correlation (ZNCC) on intensity with Normalized Gradient Correlation (NGC) on Sobel edges.
   - Added a soft boundary truncation penalty to prevent Powell's optimizer from shrinking the crop window to zero.
3. **Decoupled 3D Translation Recovery**:
   - Recovered translation `(dx, dy)` using phase correlation (`cv2.phaseCorrelate`) on zero-mean gradient magnitudes of the planet disk, bypassing translation parameters from Powell's search space.
4. **Parameter Smoothing**:
   - Smooths inclination, roll, and solar angles temporally using rolling medians.

## Files, Classes, and Methods
The feature lived in:
* **[synthesis.py](file:///home/lobdellb/repos/voyager_flyby4/src/voyager_flyby/synthesis.py)**: Contains the entire forward rendering, shading, loss calculations, and Powell optimization loops.
* **[pipeline.py](file:///home/lobdellb/repos/voyager_flyby4/src/voyager_flyby/pipeline.py)**:
  * `analyze_by_synthesis()`: Main function running 2-pass 2D fitting.
  * `analyze_by_3d_synthesis()`: Main function running decoupled 3D fitting.
  * `export_synthesis_images()`: Renders fitted planet and ring overlays on raw frames.
* **[stages.py](file:///home/lobdellb/repos/voyager_flyby4/src/voyager_flyby/stages.py)**:
  * `validate_synthesis(db_path)` and `validate_synthesis3d(db_path)`
* **[test_synthesis.py](file:///home/lobdellb/repos/voyager_flyby4/tests/test_synthesis.py)**: Unit tests for the rendering and fitting routines.
* Debugging scripts: `debug_loss_landscape.py`, `legacy_radius_model.py`, `print_loss.py`, `print_loss2.py`, `print_loss3.py`, `test_pc.py`, `test_phase_corr.py`, `test_smoothness.py`, `test_synthesis.py`, `test_synthesis2.py`, `test_terminator_phase_corr.py`.

---

## Code Archive

### 1. `src/voyager_flyby/synthesis.py`
```python
import numpy as np
import cv2
import scipy.optimize
from voyager_flyby import config as global_config

def render_saturn_model(params, width, height, config=None):
    if config is None:
        config = global_config
    x_c, y_c, R, ring_inc, ring_roll, illum_azimuth, illum_phase, trunc_left, trunc_right, trunc_top, trunc_bottom = params
    
    x = np.arange(width)
    y = np.arange(height)
    X, Y = np.meshgrid(x, y)
    dx = X - x_c
    dy = Y - y_c
    
    d2 = dx**2 + dy**2
    mask_sph = (d2 <= R**2)
    
    z_sph = np.zeros_like(dx)
    z_sph[mask_sph] = -np.sqrt(R**2 - d2[mask_sph])
    
    n_ring = np.array([
        np.sin(ring_inc) * np.cos(ring_roll),
        np.sin(ring_inc) * np.sin(ring_roll),
        np.cos(ring_inc)
    ])
    
    n_ring_z = n_ring[2] if np.abs(n_ring[2]) > 1e-8 else (1e-8 if n_ring[2] >= 0 else -1e-8)
    z_ring = -(dx * n_ring[0] + dy * n_ring[1]) / n_ring_z
    
    d_ring_3d_sq = dx**2 + dy**2 + z_ring**2
    
    r_in_ratio = getattr(config, "SYNTHESIS_RING_INNER_RATIO", 1.11)
    r_out_ratio = getattr(config, "SYNTHESIS_RING_OUTER_RATIO", 2.27)
    R_in = r_in_ratio * R
    R_out = r_out_ratio * R
    
    mask_ring = (d_ring_3d_sq >= R_in**2) & (d_ring_3d_sq <= R_out**2)
    
    z_buffer = np.full_like(dx, np.inf)
    visible_obj = np.zeros_like(dx, dtype=int)
    
    z_buffer[mask_sph] = z_sph[mask_sph]
    visible_obj[mask_sph] = 1
    
    ring_closer = mask_ring & (z_ring < z_buffer)
    z_buffer[ring_closer] = z_ring[ring_closer]
    visible_obj[ring_closer] = 2
    
    L = np.array([
        np.sin(illum_phase) * np.cos(illum_azimuth),
        np.sin(illum_phase) * np.sin(illum_azimuth),
        -np.cos(illum_phase)
    ])
    
    ambient = getattr(config, "SYNTHESIS_AMBIENT_LIGHT", 0.05)
    img = np.zeros_like(dx)
    
    if np.any(visible_obj == 1):
        sph_vis = (visible_obj == 1)
        nx_s = dx[sph_vis] / R
        ny_s = dy[sph_vis] / R
        nz_s = z_sph[sph_vis] / R
        
        I_sph = nx_s * L[0] + ny_s * L[1] + nz_s * L[2]
        I_sph = np.clip(I_sph, 0.0, 1.0)
        I_sph = ambient + (1.0 - ambient) * I_sph
        
        P_sph_x = dx[sph_vis]
        P_sph_y = dy[sph_vis]
        P_sph_z = z_sph[sph_vis]
        
        L_dot_n = L[0]*n_ring[0] + L[1]*n_ring[1] + L[2]*n_ring[2]
        L_dot_n = L_dot_n if np.abs(L_dot_n) > 1e-8 else 1e-8
        
        t_shadow = -(P_sph_x*n_ring[0] + P_sph_y*n_ring[1] + P_sph_z*n_ring[2]) / L_dot_n
        
        in_sun_dir = (t_shadow > 1e-4)
        P_sh_x = P_sph_x + t_shadow * L[0]
        P_sh_y = P_sph_y + t_shadow * L[1]
        P_sh_z = P_sph_z + t_shadow * L[2]
        d_sh_sq = P_sh_x**2 + P_sh_y**2 + P_sh_z**2
        
        in_ring_bounds = (d_sh_sq >= R_in**2) & (d_sh_sq <= R_out**2)
        shadowed = in_sun_dir & in_ring_bounds
        
        I_sph[shadowed] = ambient
        img[sph_vis] = I_sph
        
    if np.any(visible_obj == 2):
        ring_vis = (visible_obj == 2)
        I_ring = np.abs(n_ring[0]*L[0] + n_ring[1]*L[1] + n_ring[2]*L[2])
        I_ring = ambient + (1.0 - ambient) * I_ring
        I_ring_arr = np.full(np.sum(ring_vis), I_ring)
        
        P_ring_x = dx[ring_vis]
        P_ring_y = dy[ring_vis]
        P_ring_z = z_ring[ring_vis]
        
        b = P_ring_x * L[0] + P_ring_y * L[1] + P_ring_z * L[2]
        c = P_ring_x**2 + P_ring_y**2 + P_ring_z**2 - R**2
        disc = b**2 - c
        
        has_roots = (disc > 0)
        t2 = -b + np.sqrt(np.maximum(0, disc))
        in_shadow = has_roots & (t2 > 1e-4)
        
        I_ring_arr[in_shadow] = ambient
        img[ring_vis] = I_ring_arr
        
    t_l, t_r = min(trunc_left, trunc_right), max(trunc_left, trunc_right)
    t_t, t_b = min(trunc_top, trunc_bottom), max(trunc_top, trunc_bottom)
    trunc_mask = (X >= t_l) & (X <= t_r) & (Y >= t_t) & (Y <= t_b)
    img[~trunc_mask] = 0.0
    
    return img

def get_gradients(img):
    gx = cv2.Sobel(img, cv2.CV_64F, 1, 0, ksize=3)
    gy = cv2.Sobel(img, cv2.CV_64F, 0, 1, ksize=3)
    return gx, gy

def evaluate_synthesis_fit(params, real_crop, real_gx, real_gy, config=None, zncc_weight=None, evaluation_cache=None):
    if config is None:
        config = global_config
    if zncc_weight is None:
        zncc_weight = getattr(config, "SYNTHESIS_ZNCC_WEIGHT", 0.5)

    height, width = real_crop.shape
    synth = render_saturn_model(params, width, height, config)
    
    real_mean = np.mean(real_crop)
    synth_mean = np.mean(synth)
    r_cen = real_crop - real_mean
    s_cen = synth - synth_mean
    num_zncc = np.sum(r_cen * s_cen)
    den_zncc = np.sqrt(np.sum(r_cen**2) * np.sum(s_cen**2) + 1e-8)
    corr_pixels = num_zncc / den_zncc
    
    synth_gx, synth_gy = get_gradients(synth)
    num_ngc = np.sum(real_gx * synth_gx + real_gy * synth_gy)
    den_ngc = np.sqrt(np.sum(real_gx**2 + real_gy**2) * np.sum(synth_gx**2 + synth_gy**2) + 1e-8)
    corr_edges = num_ngc / den_ngc
    
    total_corr = zncc_weight * corr_pixels + (1.0 - zncc_weight) * corr_edges
    
    t_left, t_right = min(params[7], params[8]), max(params[7], params[8])
    t_top, t_bottom = min(params[9], params[10]), max(params[9], params[10])
    penalty = 15.0 * (
        (t_left / width)**2 + 
        ((width - t_right) / width)**2 + 
        (t_top / height)**2 + 
        ((height - t_bottom) / height)**2
    )
    
    loss = - total_corr + penalty
    if evaluation_cache is not None:
        evaluation_cache["last_xk"] = np.copy(params)
        evaluation_cache["last_loss"] = loss
    return loss

def evaluate_synthesis_fit_fixed_angles(params_reduced, fixed_angles, real_crop, real_gx, real_gy, config=None, zncc_weight=None, evaluation_cache=None):
    params = [
        params_reduced[0], params_reduced[1], params_reduced[2],
        fixed_angles[0], fixed_angles[1],
        fixed_angles[2], fixed_angles[3],
        params_reduced[3], params_reduced[4], params_reduced[5], params_reduced[6]
    ]
    return evaluate_synthesis_fit(params, real_crop, real_gx, real_gy, config, zncc_weight, evaluation_cache)

def fit_synthesis_to_frame(real_arr, prior_x, prior_y, prior_r, fixed_angles=None, config=None, return_history=False, zncc_weight=None):
    if config is None:
        config = global_config
    padding_ratio = getattr(config, "SYNTHESIS_ROI_PADDING_RATIO", 2.5)
    padding = int(padding_ratio * prior_r)
    h, w = real_arr.shape
    
    ymin = max(0, int(round(prior_y - padding)))
    ymax = min(h, int(round(prior_y + padding)))
    xmin = max(0, int(round(prior_x - padding)))
    xmax = min(w, int(round(prior_x + padding)))
    
    real_crop = real_arr[ymin:ymax, xmin:xmax]
    real_gx, real_gy = get_gradients(real_crop)
    real_mag = np.float32(np.sqrt(real_gx**2 + real_gy**2))
    
    crop_h, crop_w = real_crop.shape
    if crop_h < 5 or crop_w < 5:
        return None
        
    init_xc = prior_x - xmin
    init_yc = prior_y - ymin
    
    iteration_history = []
    grid_results = []
    
    if fixed_angles is not None:
        init_params_reduced = [
            init_xc, init_yc, prior_r,
            0.0, float(crop_w), 0.0, float(crop_h)
        ]
        bounds_reduced = [
            (init_xc - prior_r/2, init_xc + prior_r/2),
            (init_yc - prior_r/2, init_yc + prior_r/2),
            (prior_r * 0.90, prior_r * 1.10),
            (0.0, float(crop_w)),
            (0.0, float(crop_w)),
            (0.0, float(crop_h)),
            (0.0, float(crop_h))
        ]
        
        evaluation_cache = {
            "last_xk": None,
            "last_loss": None
        }

        def callback_pass2(xk):
            full_p = [
                xk[0], xk[1], xk[2],
                fixed_angles[0], fixed_angles[1],
                fixed_angles[2], fixed_angles[3],
                xk[3], xk[4], xk[5], xk[6]
            ]
            if evaluation_cache["last_xk"] is not None and np.allclose(full_p, evaluation_cache["last_xk"]):
                loss = evaluation_cache["last_loss"]
            else:
                loss = evaluate_synthesis_fit_fixed_angles(xk, fixed_angles, real_crop, real_gx, real_gy, config, zncc_weight, None)
            iteration_history.append({
                "params": full_p,
                "loss": loss
            })
        
        res = scipy.optimize.minimize(
            evaluate_synthesis_fit_fixed_angles,
            init_params_reduced,
            args=(fixed_angles, real_crop, real_gx, real_gy, config, zncc_weight, evaluation_cache),
            bounds=bounds_reduced,
            method="Powell",
            callback=callback_pass2 if return_history else None,
            options={"maxiter": 80, "xtol": 1e-3, "ftol": 1e-4}
        )
        
        best_params_reduced = res.x
        abs_xc = best_params_reduced[0] + xmin
        abs_yc = best_params_reduced[1] + ymin
        
        tl = min(best_params_reduced[3], best_params_reduced[4])
        tr = max(best_params_reduced[3], best_params_reduced[4])
        tt = min(best_params_reduced[5], best_params_reduced[6])
        tb = max(best_params_reduced[5], best_params_reduced[6])

        out_dict = {
            "synth_center_x": abs_xc,
            "synth_center_y": abs_yc,
            "synth_radius": best_params_reduced[2],
            "synth_ring_inclination": fixed_angles[0],
            "synth_ring_roll": fixed_angles[1],
            "synth_illum_azimuth": fixed_angles[2],
            "synth_illum_phase": fixed_angles[3],
            "synth_trunc_left": tl + xmin,
            "synth_trunc_right": tr + xmin,
            "synth_trunc_top": tt + ymin,
            "synth_trunc_bottom": tb + ymin,
            "score": -res.fun
        }
    else:
        class NoRingsConfig:
            SYNTHESIS_RING_INNER_RATIO = 1e6
            SYNTHESIS_RING_OUTER_RATIO = 0.0
            SYNTHESIS_AMBIENT_LIGHT = 0.05
        temp_inc = np.radians(50.0)
        temp_roll = 0.0
        temp_params = [init_xc, init_yc, prior_r, temp_inc, temp_roll, 0.0, np.radians(30.0), 0.0, float(crop_w), 0.0, float(crop_h)]
        temp_synth = render_saturn_model(temp_params, crop_w, crop_h, config=NoRingsConfig())
        tgx, tgy = get_gradients(temp_synth)
        temp_mag = np.float32(np.sqrt(tgx**2 + tgy**2))
        temp_mag_zero = temp_mag - np.mean(temp_mag)
        
        real_mag_zero = real_mag - np.mean(real_mag)
        
        (shift_dx, shift_dy), _ = cv2.phaseCorrelate(temp_mag_zero, real_mag_zero)
        shift_dx = np.clip(shift_dx, -prior_r/2, prior_r/2)
        shift_dy = np.clip(shift_dy, -prior_r/2, prior_r/2)
        
        init_xc += shift_dx
        init_yc += shift_dy

        init_ring_inc = np.radians(15.0)
        init_ring_roll = 0.0
        init_illum_azimuth = 0.0
        init_illum_phase = np.radians(30.0)
        
        init_params = [
            init_xc, init_yc, prior_r,
            init_ring_inc, init_ring_roll,
            init_illum_azimuth, init_illum_phase,
            0.0, float(crop_w), 0.0, float(crop_h)
        ]
        
        test_rolls = np.radians([-150.0, -90.0, -30.0, 30.0, 90.0, 150.0])
        test_incs = np.radians([30.0, 50.0, 70.0])
        
        best_start_loss = np.inf
        best_start_params = init_params.copy()
        
        for roll in test_rolls:
            for inc in test_incs:
                test_params = init_params.copy()
                test_params[3] = inc
                test_params[4] = roll
                loss = evaluate_synthesis_fit(test_params, real_crop, real_gx, real_gy, config, zncc_weight)
                grid_results.append({
                    "roll": float(roll),
                    "inc": float(inc),
                    "loss": float(loss)
                })
                if loss < best_start_loss:
                    best_start_loss = loss
                    best_start_params = test_params
        
        bounds = [
            (init_xc - prior_r/2, init_xc + prior_r/2),
            (init_yc - prior_r/2, init_yc + prior_r/2),
            (prior_r * 0.90, prior_r * 1.10),
            (0.0, np.radians(80.0)),
            (-np.pi, np.pi),
            (-np.pi, np.pi),
            (0.0, np.radians(90.0)),
            (0.0, float(crop_w)),
            (0.0, float(crop_w)),
            (0.0, float(crop_h)),
            (0.0, float(crop_h))
        ]
        
        evaluation_cache = {
            "last_xk": None,
            "last_loss": None
        }

        def callback_pass1(xk):
            full_p = list(xk)
            if evaluation_cache["last_xk"] is not None and np.allclose(full_p, evaluation_cache["last_xk"]):
                loss = evaluation_cache["last_loss"]
            else:
                loss = evaluate_synthesis_fit(xk, real_crop, real_gx, real_gy, config, zncc_weight, None)
            iteration_history.append({
                "params": full_p,
                "loss": loss
            })
            
        res = scipy.optimize.minimize(
            evaluate_synthesis_fit,
            best_start_params,
            args=(real_crop, real_gx, real_gy, config, zncc_weight, evaluation_cache),
            bounds=bounds,
            method="Powell",
            callback=callback_pass1 if return_history else None,
            options={"maxiter": 100, "xtol": 1e-3, "ftol": 1e-4}
        )
        
        best_params = res.x
        abs_xc = best_params[0] + xmin
        abs_yc = best_params[1] + ymin
        
        tl = min(best_params[7], best_params[8])
        tr = max(best_params[7], best_params[8])
        tt = min(best_params[9], best_params[10])
        tb = max(best_params[9], best_params[10])

        out_dict = {
            "synth_center_x": abs_xc,
            "synth_center_y": abs_yc,
            "synth_radius": best_params[2],
            "synth_ring_inclination": best_params[3],
            "synth_ring_roll": best_params[4],
            "synth_illum_azimuth": best_params[5],
            "synth_illum_phase": best_params[6],
            "synth_trunc_left": tl + xmin,
            "synth_trunc_right": tr + xmin,
            "synth_trunc_top": tt + ymin,
            "synth_trunc_bottom": tb + ymin,
            "score": -res.fun
        }

    if return_history:
        history_dict = {
            "iteration_history": iteration_history,
            "grid_results": grid_results,
            "crop_coords": (xmin, xmax, ymin, ymax)
        }
        return out_dict, history_dict
        
    return out_dict

def smooth_temporal_angles(synthesis_fits, window_size=25):
    if len(synthesis_fits) < 3:
        return
        
    ring_inc = np.array([f["synth_ring_inclination"] for f in synthesis_fits])
    ring_roll = np.array([f["synth_ring_roll"] for f in synthesis_fits])
    illum_az = np.array([f["synth_illum_azimuth"] for f in synthesis_fits])
    illum_ph = np.array([f["synth_illum_phase"] for f in synthesis_fits])
    
    def rolling_median(arr, w):
        res = np.zeros_like(arr)
        half = w // 2
        for idx in range(len(arr)):
            low = max(0, idx - half)
            high = min(len(arr), idx + half + 1)
            res[idx] = np.median(arr[low:high])
        return res
        
    def wrap_angle(val):
        return (val + np.pi) % (2 * np.pi) - np.pi

    smoothed_inc = rolling_median(ring_inc, window_size)
    smoothed_roll = wrap_angle(rolling_median(np.unwrap(ring_roll), window_size))
    smoothed_az = wrap_angle(rolling_median(np.unwrap(illum_az), window_size))
    smoothed_ph = rolling_median(illum_ph, window_size)
    
    for idx, fit in enumerate(synthesis_fits):
        fit["synth_ring_inclination"] = smoothed_inc[idx]
        fit["synth_ring_roll"] = smoothed_roll[idx]
        fit["synth_illum_azimuth"] = smoothed_az[idx]
        fit["synth_illum_phase"] = smoothed_ph[idx]

def evaluate_synthesis_fit_3d(params_shape, fixed_lighting_unused, real_crop, real_gx, real_gy, real_mag_zero, config=None, zncc_weight=None, evaluation_cache=None):
    if config is None:
        config = global_config
    if zncc_weight is None:
        zncc_weight = getattr(config, "SYNTHESIS_ZNCC_WEIGHT", 0.5)

    height, width = real_crop.shape
    
    R, ring_roll, illum_az, t_left, t_right, t_top, t_bottom, ring_inc, illum_ph = params_shape
    
    params_center = [width/2.0, height/2.0, R, ring_inc, ring_roll, illum_az, illum_ph, 0.0, float(width), 0.0, float(height)]
    synth_center = render_saturn_model(params_center, width, height, config)
    
    sgx, sgy = get_gradients(synth_center)
    synth_mag = np.float32(np.sqrt(sgx**2 + sgy**2))
    synth_mag_zero = synth_mag - np.mean(synth_mag)
    
    (dx, dy), _ = cv2.phaseCorrelate(synth_mag_zero, real_mag_zero)
    
    best_xc = (width/2.0) + dx
    best_yc = (height/2.0) + dy
    
    params_exact = [best_xc, best_yc, R, ring_inc, ring_roll, illum_az, illum_ph, t_left, t_right, t_top, t_bottom]
    loss = evaluate_synthesis_fit(params_exact, real_crop, real_gx, real_gy, config, zncc_weight)
    
    if evaluation_cache is not None:
        evaluation_cache["last_xk"] = np.copy(params_shape)
        evaluation_cache["last_loss"] = loss
        evaluation_cache["last_params_exact"] = params_exact
        
    return loss

def fit_synthesis_3d_to_frame(real_arr, prior_x, prior_y, prior_r, prior_inc, prior_roll, fixed_az, fixed_ph, config=None, return_history=False, zncc_weight=None):
    if config is None:
        config = global_config
    
    padding_ratio = getattr(config, "SYNTHESIS_ROI_PADDING_RATIO", 2.5)
    padding = int(padding_ratio * prior_r)
    h, w = real_arr.shape
    
    ymin = max(0, int(round(prior_y - padding)))
    ymax = min(h, int(round(prior_y + padding)))
    xmin = max(0, int(round(prior_x - padding)))
    xmax = min(w, int(round(prior_x + padding)))
    
    real_crop = real_arr[ymin:ymax, xmin:xmax]
    real_gx, real_gy = get_gradients(real_crop)
    real_mag = np.float32(np.sqrt(real_gx**2 + real_gy**2))
    real_mag_zero = real_mag - np.mean(real_mag)
    
    crop_h, crop_w = real_crop.shape
    if crop_h < 5 or crop_w < 5:
        return None
        
    init_shape = [
        prior_r, prior_roll, fixed_az,
        0.0, float(crop_w), 0.0, float(crop_h),
        prior_inc, fixed_ph
    ]
    
    bounds = [
        (prior_r * 0.85, prior_r * 1.15),
        (-np.pi, np.pi),
        (-np.pi, np.pi),
        (0.0, float(crop_w)),
        (0.0, float(crop_w)),
        (0.0, float(crop_h)),
        (0.0, float(crop_h)),
        (max(0.0, prior_inc - np.radians(5.0)), min(np.pi/2, prior_inc + np.radians(5.0))),
        (max(0.0, fixed_ph - np.radians(5.0)), min(np.pi, fixed_ph + np.radians(5.0)))
    ]
    
    history = {
        "crop_coords": [xmin, xmax, ymin, ymax],
        "iteration_history": []
    }
    
    evaluation_cache = {
        "last_xk": None,
        "last_loss": None,
        "last_params_exact": None
    }
    
    def callback(xk):
        if return_history:
            if evaluation_cache["last_xk"] is not None and np.allclose(xk, evaluation_cache["last_xk"]):
                loss = evaluation_cache["last_loss"]
                params_exact = evaluation_cache["last_params_exact"]
            else:
                loss = evaluate_synthesis_fit_3d(xk, None, real_crop, real_gx, real_gy, real_mag_zero, config, zncc_weight, None)
                R, ring_roll, illum_az, t_left, t_right, t_top, t_bottom, ring_inc, illum_ph = xk
                params_center = [crop_w/2.0, crop_h/2.0, R, ring_inc, ring_roll, illum_az, illum_ph, 0.0, float(crop_w), 0.0, float(crop_h)]
                synth_center = render_saturn_model(params_center, crop_w, crop_h, config)
                sgx, sgy = get_gradients(synth_center)
                synth_mag = np.float32(np.sqrt(sgx**2 + sgy**2))
                synth_mag_zero = synth_mag - np.mean(synth_mag)
                (dx, dy), _ = cv2.phaseCorrelate(synth_mag_zero, real_mag_zero)
                abs_xc = (crop_w/2.0) + dx
                abs_yc = (crop_h/2.0) + dy
                params_exact = [abs_xc, abs_yc, R, ring_inc, ring_roll, illum_az, illum_ph, t_left, t_right, t_top, t_bottom]
            
            history["iteration_history"].append({
                "params": params_exact,
                "loss": loss
            })

    res = scipy.optimize.minimize(
        evaluate_synthesis_fit_3d,
        init_shape,
        args=(None, real_crop, real_gx, real_gy, real_mag_zero, config, zncc_weight, evaluation_cache),
        bounds=bounds,
        method="Powell",
        callback=callback,
        options={"maxiter": 80, "xtol": 1e-3, "ftol": 1e-4}
    )
    
    R, ring_roll, illum_az, t_left, t_right, t_top, t_bottom, ring_inc, illum_ph = res.x
    params_center = [crop_w/2.0, crop_h/2.0, R, ring_inc, ring_roll, illum_az, illum_ph, 0.0, float(crop_w), 0.0, float(crop_h)]
    synth_center = render_saturn_model(params_center, crop_w, crop_h, config)
    sgx, sgy = get_gradients(synth_center)
    synth_mag = np.float32(np.sqrt(sgx**2 + sgy**2))
    synth_mag_zero = synth_mag - np.mean(synth_mag)
    (dx, dy), _ = cv2.phaseCorrelate(synth_mag_zero, real_mag_zero)
    
    abs_xc = (crop_w/2.0) + dx + xmin
    abs_yc = (crop_h/2.0) + dy + ymin
    
    tl = min(t_left, t_right)
    tr = max(t_left, t_right)
    tt = min(t_top, t_bottom)
    tb = max(t_top, t_bottom)

    out_dict = {
        "synth3d_center_x": abs_xc,
        "synth3d_center_y": abs_yc,
        "synth3d_radius": R,
        "synth3d_ring_inclination": ring_inc,
        "synth3d_ring_roll": ring_roll,
        "synth3d_illum_azimuth": illum_az,
        "synth3d_illum_phase": illum_ph,
        "synth3d_trunc_left": tl + xmin,
        "synth3d_trunc_right": tr + xmin,
        "synth3d_trunc_top": tt + ymin,
        "synth3d_trunc_bottom": tb + ymin,
        "score_3d": -res.fun
    }
    
    if return_history:
        if not history["iteration_history"] or history["iteration_history"][-1]["loss"] != res.fun:
            params_exact = [(crop_w/2.0) + dx, (crop_h/2.0) + dy, R, ring_inc, ring_roll, illum_az, illum_ph, t_left, t_right, t_top, t_bottom]
            history["iteration_history"].append({
                "params": params_exact,
                "loss": res.fun
            })
        return out_dict, history
        
    return out_dict
```

### 2. `pipeline.py` Synthesis Fitting & Export Functions
```python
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
        fit = fit_synthesis_to_frame(arr, prior_x, prior_y, prior_r, fixed_angles=None)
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
        # Check if we have pre-existing results
        cursor = conn.cursor()
        cursor.execute("SELECT count(*) FROM image_analysis WHERE synth_center_x IS NOT NULL")
        existing_count = cursor.fetchone()[0]
    finally:
        conn.close()

    if existing_count > 0 and not recompute:
        print(f"Found {existing_count} synthesis fits already computed. Skipping Pass 1 (Use recompute=True to force).")
        # Load them from DB to populate fits list
        pass1_fits = []
        for row in records:
            if row["synth_center_x"] is not None:
                pass1_fits.append({
                    "synth_center_x": row["synth_center_x"],
                    "synth_center_y": row["synth_center_y"],
                    "synth_radius": row["synth_radius"],
                    "synth_ring_inclination": row["synth_ring_inclination"],
                    "synth_ring_roll": row["synth_ring_roll"],
                    "synth_illum_azimuth": row["synth_illum_azimuth"],
                    "synth_illum_phase": row["synth_illum_phase"],
                    "synth_trunc_left": row["synth_trunc_left"],
                    "synth_trunc_right": row["synth_trunc_right"],
                    "synth_trunc_top": row["synth_trunc_top"],
                    "synth_trunc_bottom": row["synth_trunc_bottom"]
                })
            else:
                pass1_fits.append(None)
    else:
        # --- Pass 1: Optimize all parameters per frame ---
        print("\n--- Synthesis Pass 1: Global Powell Fit ---")
        pass1_args = []
        for row in records:
            # Check if COG is available, otherwise Hough, otherwise fallback
            px = row["spring_center_x"] if row["spring_center_x"] is not None else (
                 row["cog_x"] if row["cog_x"] is not None else (
                 row["saturn_center_x"] if row["saturn_center_x"] is not None else 500.0))
            py = row["spring_center_y"] if row["spring_center_y"] is not None else (
                 row["cog_y"] if row["cog_y"] is not None else (
                 row["saturn_center_y"] if row["saturn_center_y"] is not None else 500.0))
            pr = row["saturn_radius"] if (row["saturn_radius"] is not None and row["saturn_radius"] > 0) else 150.0
            
            pass1_args.append((row["pickle_path"], px, py, pr))

        pass1_fits = [None] * len(records)
        num_workers = getattr(config, "SYNTHESIS_NUM_WORKERS", 8)
        
        with ProcessPoolExecutor(max_workers=num_workers) as executor:
            results = list(tqdm(
                executor.map(_fit_frame_pass1, pass1_args),
                total=len(pass1_args),
                desc="Running Pass 1 Powell Fits"
            ))

        for idx, (fit, err) in enumerate(results):
            row = records[idx]
            if err is not None or fit is None:
                if err is not None:
                    print(f"Warning: Worker failed in Pass 1 on {row['img_member']}: {err}")
                # Fallback to prior values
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
                    "synth_trunc_bottom": 1000.0
                }
            pass1_fits[idx] = fit

    if pass1_only:
        print("Pass 1 only requested. Writing Pass 1 results to database...")
        for idx, fit in enumerate(pass1_fits):
            row = records[idx]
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
                dirty_synthesis=0
            )
        print("[Synthesis] Done.")
        return

    # --- Pass 1.5: Smooth angles temporally ---
    print("\n--- Synthesis Pass 1.5: Rolling-Median Filtering of Angles ---")
    valid_fits = [f for f in pass1_fits if f is not None]
    
    # Scale window size dynamically based on subsampling step (Issue #23)
    window = max(3, 25 // step)
    if window % 2 == 0:
        window += 1
        
    smooth_temporal_angles(valid_fits, window_size=window)

    # --- Pass 2: Re-fit translation/scale with fixed smoothed angles ---
    print("\n--- Synthesis Pass 2: Refitting center and radius ---")
    pass2_args = []
    for idx, row in enumerate(records):
        fit = pass1_fits[idx]
        px = fit["synth_center_x"]
        py = fit["synth_center_y"]
        pr = fit["synth_radius"]
        fixed_angles = [
            fit["synth_ring_inclination"],
            fit["synth_ring_roll"],
            fit["synth_illum_azimuth"],
            fit["synth_illum_phase"]
        ]
        pass2_args.append((row["pickle_path"], px, py, pr, fixed_angles))

    final_fits = [None] * len(records)
    num_workers = getattr(config, "SYNTHESIS_NUM_WORKERS", 8)
    
    with ProcessPoolExecutor(max_workers=num_workers) as executor:
        results = list(tqdm(
            executor.map(_fit_frame_pass2, pass2_args),
            total=len(pass2_args),
            desc="Running Pass 2 Powell Fits"
        ))

    for idx, (fit, err) in enumerate(results):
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

    # Filter out records where spacecraft distance or resolution is missing
    valid_records = []
    for r in records:
        if r.get("resolution_km_per_px") is not None and r.get("observer_ring_elevation_deg") is not None:
            valid_records = records
            break
            
    if not valid_records:
        print("Error: No image geometry vectors populated. Run fetch-geometry first.")
        return

    print("\n--- Decoupled 3D Synthesis: Prior-Locked Shape Search ---")
    pass_args = []
    
    for row in records:
        # Priors
        dist = row["spacecraft_distance_km"]
        res = row["resolution_km_per_px"]
        elev = row["observer_ring_elevation_deg"]
        phase = row["phase_angle_deg"]
        
        # Saturn equatorial radius in km
        r_saturn = 60268.0
        prior_r = r_saturn / res
        
        prior_inc = np.radians(90.0 - abs(elev))
        prior_roll = 0.0 # Will sweep
        
        # lighting priors
        fixed_az = 0.0 # local search
        fixed_ph = np.radians(phase)
        
        px = row["spring_center_x"] if row["spring_center_x"] is not None else (
             row["cog_x"] if row["cog_x"] is not None else 500.0)
        py = row["spring_center_y"] if row["spring_center_y"] is not None else (
             row["cog_y"] if row["cog_y"] is not None else 500.0)
             
        pass_args.append((
            row["pickle_path"],
            px, py, prior_r,
            prior_inc, prior_roll,
            fixed_az, fixed_ph
        ))

    fits = [None] * len(records)
    num_workers = getattr(config, "SYNTHESIS_NUM_WORKERS", 8)
    
    with ProcessPoolExecutor(max_workers=num_workers) as executor:
        results = list(tqdm(
            executor.map(_fit_frame_3d_pass, pass_args),
            total=len(pass_args),
            desc="Running Decoupled 3D Powell Fits"
        ))

    for idx, (fit, err) in enumerate(results):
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
    print(f"\n[Export Synthesis] Writing overlay images to {output_dir}...")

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
        print("No target images found to export synthesis overlays.")
        return

    for index, row in enumerate(tqdm(records, desc="Exporting Synthesis Overlays")):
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

        # Draw overlays: choose 3D if available, else 2D synthesis results
        has_3d = (row['synth3d_center_x'] is not None and row['synth3d_center_y'] is not None)
        
        if has_3d:
            cx = row['synth3d_center_x']
            cy = row['synth3d_center_y']
            R = row['synth3d_radius']
            inc = row['synth3d_ring_inclination']
            roll = row['synth3d_ring_roll']
        else:
            cx = row['synth_center_x']
            cy = row['synth_center_y']
            R = row['synth_radius']
            inc = row['synth_ring_inclination']
            roll = row['synth_ring_roll']

        if cx is not None and cy is not None and R is not None and R > 0:
            cx, cy = int(cx), int(cy)
        else:
            # Fall back to image center if no fit found
            cx, cy = W // 2, H // 2
            R = 150.0
            inc = np.radians(15.0)
            roll = 0.0

        offset_x = new_W // 2 - cx
        offset_y = new_H // 2 - cy

        new_img = Image.new("RGB", (new_W, new_H), color=(0, 0, 0))
        new_img.paste(img, (offset_x, offset_y))

        # Render geometric vector overlays on top of the image
        # Center in padded coordinate space
        p_cx = new_W // 2
        p_cy = new_H // 2
        
        overlay = Image.new("RGBA", (new_W, new_H), (0, 0, 0, 0))
        draw_ov = ImageDraw.Draw(overlay)
        
        # 1. Draw Saturn disk (green boundary)
        draw_ov.ellipse(
            [p_cx - R, p_cy - R, p_cx + R, p_cy + R],
            outline=(0, 255, 0, 160),
            width=4
        )
        
        # 2. Draw rings boundaries (outer & inner ellipses)
        # Ring plane normal projection math:
        # semi-minor axis = semi-major axis * cos(inclination)
        # rotated by roll angle
        r_in = R * getattr(config, "SYNTHESIS_RING_INNER_RATIO", 1.11)
        r_out = R * getattr(config, "SYNTHESIS_RING_OUTER_RATIO", 2.27)
        
        for r_rad, color in [(r_in, (0, 255, 255, 140)), (r_out, (0, 255, 255, 180))]:
            # Generate rotated ellipse points
            pts = []
            cos_inc = np.cos(inc)
            for theta in np.linspace(0, 2*np.pi, 120):
                # Point in ring-plane space
                rx = r_rad * np.cos(theta)
                ry = r_rad * np.sin(theta)
                
                # Project onto camera space (roll rotation + minor axis scale)
                # x' = rx*cos(roll) - ry*sin(roll)*cos(inc)
                # y' = rx*sin(roll) + ry*cos(roll)*cos(inc)
                px_rot = rx * np.cos(roll) - ry * np.sin(roll) * cos_inc
                py_rot = rx * np.sin(roll) + ry * np.cos(roll) * cos_inc
                
                pts.append((p_cx + px_rot, p_cy + py_rot))
                
            draw_ov.line(pts, fill=color, width=4)

        # Merge layers
        composited = Image.alpha_composite(new_img.convert("RGBA"), overlay)
        final_img = composited.convert("RGB")

        # Annotations
        draw = ImageDraw.Draw(final_img)
        draw.text(getattr(config, "ANNOTATE_TEXT_POSITION", (50, 50)), f"{index:05d}", fill=getattr(config, "ANNOTATE_TEXT_COLOR", (255, 255, 255)), font=prop_font)
        
        obs_date = _parse_pvl_date(row["start_time"])
        if obs_date is not None:
            draw.text(getattr(config, "ANNOTATE_DATE_POSITION", (50, 950)), obs_date.strftime("%Y-%m-%d %H:%M:%S"),
                      fill=getattr(config, "ANNOTATE_TEXT_COLOR", (255, 255, 255)), font=prop_font)

        final_img.save(export_path, format="JPEG")
```

---
Commit Hash: 4474287c1b54f9a5e5bc1b9614a7447291265e14
