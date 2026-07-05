import numpy as np
import cv2
import scipy.optimize
from voyager_flyby import config as global_config

def render_saturn_model(params, width, height, config=None):
    """Renders a simplified 3D geometric model of Saturn and its rings.
    
    Parameters:
        params: list of [x_c, y_c, R, ring_inc, ring_roll, illum_azimuth, illum_phase,
                         trunc_left, trunc_right, trunc_top, trunc_bottom]
        width, height: dimensions of output image.
    """
    if config is None:
        config = global_config
    x_c, y_c, R, ring_inc, ring_roll, illum_azimuth, illum_phase, trunc_left, trunc_right, trunc_top, trunc_bottom = params
    
    # 1. Setup coordinate grid
    x = np.arange(width)
    y = np.arange(height)
    X, Y = np.meshgrid(x, y)
    dx = X - x_c
    dy = Y - y_c
    
    # 2. Sphere intersection (Saturn body)
    d2 = dx**2 + dy**2
    mask_sph = (d2 <= R**2)
    
    z_sph = np.zeros_like(dx)
    z_sph[mask_sph] = -np.sqrt(R**2 - d2[mask_sph])
    
    # 3. Ring intersection
    # Normal to the ring plane (pointing toward positive Z)
    n_ring = np.array([
        np.sin(ring_inc) * np.cos(ring_roll),
        np.sin(ring_inc) * np.sin(ring_roll),
        np.cos(ring_inc)
    ])
    
    # Division by zero guard for edge-on rings (preserving sign for small negative cosines)
    n_ring_z = n_ring[2] if np.abs(n_ring[2]) > 1e-8 else (1e-8 if n_ring[2] >= 0 else -1e-8)
    
    # Depth where ray intersects ring plane: dx*nx + dy*ny + z*nz = 0
    z_ring = -(dx * n_ring[0] + dy * n_ring[1]) / n_ring_z
    
    # 3D distance of ring intersection point from center
    d_ring_3d_sq = dx**2 + dy**2 + z_ring**2
    
    # Ring bounds
    r_in_ratio = getattr(config, "SYNTHESIS_RING_INNER_RATIO", 1.11)
    r_out_ratio = getattr(config, "SYNTHESIS_RING_OUTER_RATIO", 2.27)
    R_in = r_in_ratio * R
    R_out = r_out_ratio * R
    
    mask_ring = (d_ring_3d_sq >= R_in**2) & (d_ring_3d_sq <= R_out**2)
    
    # 4. Z-Buffer Visibility
    z_buffer = np.full_like(dx, np.inf)
    visible_obj = np.zeros_like(dx, dtype=int)  # 0=bg, 1=sphere, 2=ring
    
    # Sphere visibility
    z_buffer[mask_sph] = z_sph[mask_sph]
    visible_obj[mask_sph] = 1
    
    # Ring visibility (closer than sphere)
    ring_closer = mask_ring & (z_ring < z_buffer)
    z_buffer[ring_closer] = z_ring[ring_closer]
    visible_obj[ring_closer] = 2
    
    # 5. Shading and Shadows
    # Solar illumination vector
    L = np.array([
        np.sin(illum_phase) * np.cos(illum_azimuth),
        np.sin(illum_phase) * np.sin(illum_azimuth),
        -np.cos(illum_phase)
    ])
    
    ambient = getattr(config, "SYNTHESIS_AMBIENT_LIGHT", 0.05)
    img = np.zeros_like(dx)
    
    # 5a. Sphere pixels
    if np.any(visible_obj == 1):
        sph_vis = (visible_obj == 1)
        # Normal vectors
        nx_s = dx[sph_vis] / R
        ny_s = dy[sph_vis] / R
        nz_s = z_sph[sph_vis] / R
        
        # Lambertian diffuse term
        I_sph = nx_s * L[0] + ny_s * L[1] + nz_s * L[2]
        I_sph = np.clip(I_sph, 0.0, 1.0)
        I_sph = ambient + (1.0 - ambient) * I_sph
        
        # Ring-on-sphere shadow: point P_sph to sun ray intersects ring plane
        P_sph_x = dx[sph_vis]
        P_sph_y = dy[sph_vis]
        P_sph_z = z_sph[sph_vis]
        
        L_dot_n = L[0]*n_ring[0] + L[1]*n_ring[1] + L[2]*n_ring[2]
        L_dot_n = L_dot_n if np.abs(L_dot_n) > 1e-8 else 1e-8
        
        t_shadow = -(P_sph_x*n_ring[0] + P_sph_y*n_ring[1] + P_sph_z*n_ring[2]) / L_dot_n
        
        # If intersection is in front of the sphere towards the sun
        in_sun_dir = (t_shadow > 1e-4)
        P_sh_x = P_sph_x + t_shadow * L[0]
        P_sh_y = P_sph_y + t_shadow * L[1]
        P_sh_z = P_sph_z + t_shadow * L[2]
        d_sh_sq = P_sh_x**2 + P_sh_y**2 + P_sh_z**2
        
        in_ring_bounds = (d_sh_sq >= R_in**2) & (d_sh_sq <= R_out**2)
        shadowed = in_sun_dir & in_ring_bounds
        
        I_sph[shadowed] = ambient
        img[sph_vis] = I_sph
        
    # 5b. Ring pixels
    if np.any(visible_obj == 2):
        ring_vis = (visible_obj == 2)
        # Rings are flat, diffuse flat shading
        I_ring = np.abs(n_ring[0]*L[0] + n_ring[1]*L[1] + n_ring[2]*L[2])
        I_ring = ambient + (1.0 - ambient) * I_ring
        I_ring_arr = np.full(np.sum(ring_vis), I_ring)
        
        # Sphere-on-ring shadow: line P_ring + t*L intersects sphere of radius R
        P_ring_x = dx[ring_vis]
        P_ring_y = dy[ring_vis]
        P_ring_z = z_ring[ring_vis]
        
        b = P_ring_x * L[0] + P_ring_y * L[1] + P_ring_z * L[2]
        c = P_ring_x**2 + P_ring_y**2 + P_ring_z**2 - R**2
        disc = b**2 - c
        
        # Ray intersects sphere if discriminant > 0 and the roots t > 0
        has_roots = (disc > 0)
        t2 = -b + np.sqrt(np.maximum(0, disc))
        in_shadow = has_roots & (t2 > 1e-4)
        
        I_ring_arr[in_shadow] = ambient
        img[ring_vis] = I_ring_arr
        
    # 6. Apply truncation mask (ensuring bounds are ordered)
    t_l, t_r = min(trunc_left, trunc_right), max(trunc_left, trunc_right)
    t_t, t_b = min(trunc_top, trunc_bottom), max(trunc_top, trunc_bottom)
    trunc_mask = (X >= t_l) & (X <= t_r) & (Y >= t_t) & (Y <= t_b)
    img[~trunc_mask] = 0.0
    
    return img

def get_gradients(img):
    """Computes Sobel horizontal and vertical gradients."""
    gx = cv2.Sobel(img, cv2.CV_64F, 1, 0, ksize=3)
    gy = cv2.Sobel(img, cv2.CV_64F, 0, 1, ksize=3)
    return gx, gy

def evaluate_synthesis_fit(params, real_crop, real_gx, real_gy, config=None, zncc_weight=None, evaluation_cache=None):
    """Objective function calculating negative gradient correlation with area-based truncation penalty."""
    if config is None:
        config = global_config
    if zncc_weight is None:
        zncc_weight = getattr(config, "SYNTHESIS_ZNCC_WEIGHT", 0.5)

    height, width = real_crop.shape
    synth = render_saturn_model(params, width, height, config)
    
    # Calculate ZNCC (Pixels)
    real_mean = np.mean(real_crop)
    synth_mean = np.mean(synth)
    r_cen = real_crop - real_mean
    s_cen = synth - synth_mean
    num_zncc = np.sum(r_cen * s_cen)
    den_zncc = np.sqrt(np.sum(r_cen**2) * np.sum(s_cen**2) + 1e-8)
    corr_pixels = num_zncc / den_zncc
    
    # Calculate NGC (Edges)
    synth_gx, synth_gy = get_gradients(synth)
    num_ngc = np.sum(real_gx * synth_gx + real_gy * synth_gy)
    den_ngc = np.sqrt(np.sum(real_gx**2 + real_gy**2) * np.sum(synth_gx**2 + synth_gy**2) + 1e-8)
    corr_edges = num_ngc / den_ngc
    
    total_corr = zncc_weight * corr_pixels + (1.0 - zncc_weight) * corr_edges
    
    # Truncation boundary area penalty: penalize shrinking of the box (ensuring bounds are ordered)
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
    """Evaluates fit optimizing only center, radius, and truncation, keeping angles fixed."""
    # params_reduced: [x_c, y_c, R, trunc_left, trunc_right, trunc_top, trunc_bottom]
    # fixed_angles: [ring_inc, ring_roll, illum_azimuth, illum_phase]
    params = [
        params_reduced[0], params_reduced[1], params_reduced[2],
        fixed_angles[0], fixed_angles[1],
        fixed_angles[2], fixed_angles[3],
        params_reduced[3], params_reduced[4], params_reduced[5], params_reduced[6]
    ]
    return evaluate_synthesis_fit(params, real_crop, real_gx, real_gy, config, zncc_weight, evaluation_cache)

def fit_synthesis_to_frame(real_arr, prior_x, prior_y, prior_r, fixed_angles=None, config=None, return_history=False, zncc_weight=None):
    """Fits the 3D Saturn model parameters to a single frame using SciPy Powell minimizer."""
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
        # Invalid small crop fallback
        return None
        
    init_xc = prior_x - xmin
    init_yc = prior_y - ymin
    
    iteration_history = []
    grid_results = []
    
    if fixed_angles is not None:
        # Pass 2: Optimize only center, radius, and truncation
        init_params_reduced = [
            init_xc, init_yc, prior_r,
            0.0, float(crop_w), 0.0, float(crop_h)
        ]
        bounds_reduced = [
            (init_xc - prior_r/2, init_xc + prior_r/2),
            (init_yc - prior_r/2, init_yc + prior_r/2),
            (prior_r * 0.90, prior_r * 1.10), # Tight radius bounds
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
        
        # Ensure final truncation bounds are ordered when writing to output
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
        # Pass 1: Optimize all 11 parameters
        # Refine center prior using phase correlation on zero-mean gradient magnitudes of Saturn body (Issue #24)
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
        
        # 18-point coarse grid sweep for starting basin: 6 rolls x 3 inclinations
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
        
        # Apply strict physical bounds
        bounds = [
            (init_xc - prior_r/2, init_xc + prior_r/2),
            (init_yc - prior_r/2, init_yc + prior_r/2),
            (prior_r * 0.90, prior_r * 1.10), # Tight radius bounds
            (0.0, np.radians(80.0)),           # Limit inclination to equator flyby tilt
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
        
        # Ensure final truncation bounds are ordered when writing to output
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
    """Smooths estimated ring and illumination angles using a rolling median filter."""
    if len(synthesis_fits) < 3:
        return
        
    ring_inc = np.array([f["synth_ring_inclination"] for f in synthesis_fits])
    ring_roll = np.array([f["synth_ring_roll"] for f in synthesis_fits])
    illum_az = np.array([f["synth_illum_azimuth"] for f in synthesis_fits])
    illum_ph = np.array([f["synth_illum_phase"] for f in synthesis_fits])
    
    # 1D rolling median helper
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
    
    # Step 1: Render un-truncated model centered in crop to find translation
    params_center = [width/2.0, height/2.0, R, ring_inc, ring_roll, illum_az, illum_ph, 0.0, float(width), 0.0, float(height)]
    synth_center = render_saturn_model(params_center, width, height, config)
    
    sgx, sgy = get_gradients(synth_center)
    synth_mag = np.float32(np.sqrt(sgx**2 + sgy**2))
    synth_mag_zero = synth_mag - np.mean(synth_mag)
    
    # Use phase correlate on zero-mean gradients to find best shift
    (dx, dy), _ = cv2.phaseCorrelate(synth_mag_zero, real_mag_zero)
    
    # Step 2: Evaluate the exact objective at the optimal center with truncation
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
                # Recover translation manually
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
    
    # Recover translation
    R, ring_roll, illum_az, t_left, t_right, t_top, t_bottom, ring_inc, illum_ph = res.x
    params_center = [crop_w/2.0, crop_h/2.0, R, ring_inc, ring_roll, illum_az, illum_ph, 0.0, float(crop_w), 0.0, float(crop_h)]
    synth_center = render_saturn_model(params_center, crop_w, crop_h, config)
    sgx, sgy = get_gradients(synth_center)
    synth_mag = np.float32(np.sqrt(sgx**2 + sgy**2))
    synth_mag_zero = synth_mag - np.mean(synth_mag)
    (dx, dy), _ = cv2.phaseCorrelate(synth_mag_zero, real_mag_zero)
    
    abs_xc = (crop_w/2.0) + dx + xmin
    abs_yc = (crop_h/2.0) + dy + ymin
    
    # Ensure final truncation bounds are ordered when writing to output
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
        # Append final state if not already there
        if not history["iteration_history"] or history["iteration_history"][-1]["loss"] != res.fun:
            params_exact = [(crop_w/2.0) + dx, (crop_h/2.0) + dy, R, ring_inc, ring_roll, illum_az, illum_ph, t_left, t_right, t_top, t_bottom]
            history["iteration_history"].append({
                "params": params_exact,
                "loss": res.fun
            })
        return out_dict, history
        
    return out_dict
