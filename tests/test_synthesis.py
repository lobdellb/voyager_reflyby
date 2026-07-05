import numpy as np
import pytest
from voyager_flyby.synthesis import render_saturn_model, fit_synthesis_to_frame, smooth_temporal_angles


def test_sphere_and_ring_render():
    # Render on a 100x100 grid
    width, height = 100, 100
    R = 20.0
    xc, yc = 50.0, 50.0
    
    # Face-on view (no inclination, no roll)
    # Sun pointing straight along the camera direction (illum_phase = 0)
    # No truncation
    params = [
        xc, yc, R,
        0.0, 0.0,
        0.0, 0.0,
        0.0, 100.0, 0.0, 100.0
    ]
    
    img = render_saturn_model(params, width, height)
    
    # Center pixel should have maximum Lambertian shading (1.0)
    assert np.abs(img[50, 50] - 1.0) < 1e-4
    
    # Boundary of the sphere: at distance 20, intensity drops to ambient (0.05)
    # Pixel (50, 70) is exactly distance 20 from center (50, 50)
    assert np.abs(img[50, 70] - 0.05) < 1e-4
    
    # Beyond radius 20, we hit the rings (inner ring starts at 1.11 * R = 22.2)
    # At pixel (50, 71) distance is 21, so it is in the gap (value 0.0)
    assert img[50, 71] == 0.0
    
    # Inner ring starts at 1.11 * R = 22.2, outer at 2.27 * R = 45.4
    # Pixel (50, 80) is distance 30, which lies in the ring zone.
    # Ring incidence shading: cos(0) = 1.0, so ring intensity should be 1.0
    assert np.abs(img[50, 80] - 1.0) < 1e-4
    
    # Pixel (50, 99) is distance 49, which is beyond outer ring (value 0.0)
    assert img[50, 99] == 0.0


def test_truncation_masking():
    width, height = 100, 100
    R = 20.0
    xc, yc = 50.0, 50.0
    
    # Crop boundaries
    tl, tr, tt, tb = 40.0, 60.0, 40.0, 60.0
    
    params = [
        xc, yc, R,
        0.0, 0.0,
        0.0, 0.0,
        tl, tr, tt, tb
    ]
    
    img = render_saturn_model(params, width, height)
    
    # Any pixel outside the truncation bounds [40, 60] must be exactly 0
    assert np.all(img[:40, :] == 0.0)
    assert np.all(img[61:, :] == 0.0)
    assert np.all(img[:, :40] == 0.0)
    assert np.all(img[:, 61:] == 0.0)
    
    # Center pixel is inside bounds, so it should be visible
    assert img[50, 50] > 0.0


def test_truncation_swapping():
    width, height = 100, 100
    R = 20.0
    xc, yc = 50.0, 50.0
    
    # Correctly ordered crop boundaries
    params_ordered = [
        xc, yc, R,
        0.0, 0.0,
        0.0, 0.0,
        40.0, 60.0, 40.0, 60.0
    ]
    img_ordered = render_saturn_model(params_ordered, width, height)
    
    # Swapped crop boundaries
    params_swapped = [
        xc, yc, R,
        0.0, 0.0,
        0.0, 0.0,
        60.0, 40.0, 60.0, 40.0
    ]
    img_swapped = render_saturn_model(params_swapped, width, height)
    
    # Both images should be identical
    assert np.all(img_ordered == img_swapped)
    assert img_swapped[50, 50] > 0.0



def test_shadowing_mechanics():
    width, height = 100, 100
    R = 20.0
    xc, yc = 50.0, 50.0
    
    # Inclined view so we can see shadows cast by the sphere on rings
    # ring_inc = 30 deg, ring_roll = 0
    # illum_phase = 40 deg, illum_azimuth = 0
    params = [
        xc, yc, R,
        np.radians(30.0), 0.0,
        0.0, np.radians(40.0),
        0.0, 100.0, 0.0, 100.0
    ]
    
    img = render_saturn_model(params, width, height)
    
    # The sun is in the plane of ring_roll = 0 but tilted by 40 deg.
    # Therefore, the sphere should cast a shadow on the rings on the side away from the sun.
    # Let's verify that shadowed pixels in the ring zone have the ambient value (0.05)
    # ring pixels on the far side of the planet Z-direction
    # We can check the difference between the (+y) side and (-y) side.
    # In this coordinate frame, the y-axis points down (rows).
    # Let's inspect the values.
    # Just verify that there are some ring pixels (intensity > 0.0) and some shadow pixels (intensity == 0.05)
    # within the active ring zone.
    ring_pixels = img[img > 0.0]
    # Ring pixels are either illuminated (value ~ 0.8-1.0) or shadowed (ambient 0.05)
    assert np.any(np.abs(ring_pixels - 0.05) < 1e-4)


def test_optimizer_convergence():
    # Generate a synthetic image with known ground-truth parameters
    width, height = 160, 160
    R_gt = 30.0
    xc_gt, yc_gt = 84.0, 76.0
    
    # Standard viewing angles, no truncation for simplicity
    gt_params = [
        xc_gt, yc_gt, R_gt,
        np.radians(20.0), np.radians(10.0),
        np.radians(15.0), np.radians(25.0),
        0.0, 160.0, 0.0, 160.0
    ]
    
    # Render the target frame
    target_img = render_saturn_model(gt_params, width, height)
    
    # 1. Test Pass 1 convergence (11 parameters)
    # Perturb the priors slightly
    prior_x = xc_gt - 1.5
    prior_y = yc_gt + 1.5
    prior_r = R_gt + 1.0
    
    fit = fit_synthesis_to_frame(target_img, prior_x, prior_y, prior_r)
    
    assert fit is not None
    # We expect the optimizer to find coordinates very close to the ground truth
    assert np.abs(fit["synth_center_x"] - xc_gt) < 1.0
    assert np.abs(fit["synth_center_y"] - yc_gt) < 1.0
    assert np.abs(fit["synth_radius"] - R_gt) < 1.0
    
    # Check that angles converged nicely
    assert np.abs(np.degrees(fit["synth_ring_inclination"]) - 20.0) < 5.0
    assert np.abs(np.degrees(fit["synth_ring_roll"]) - 10.0) < 5.0
    assert np.abs(np.degrees(fit["synth_illum_azimuth"]) - 15.0) < 5.0
    assert np.abs(np.degrees(fit["synth_illum_phase"]) - 25.0) < 5.0
    
    # 2. Test Pass 2 convergence (fixed angles)
    fixed_angles = [
        np.radians(20.0),
        np.radians(10.0),
        np.radians(15.0),
        np.radians(25.0)
    ]
    fit_pass2 = fit_synthesis_to_frame(target_img, prior_x, prior_y, prior_r, fixed_angles=fixed_angles)
    
    assert fit_pass2 is not None
    assert np.abs(fit_pass2["synth_center_x"] - xc_gt) < 0.5
    assert np.abs(fit_pass2["synth_center_y"] - yc_gt) < 0.5
    assert np.abs(fit_pass2["synth_radius"] - R_gt) < 0.5


def test_temporal_smoothing():
    fits = [
        {
            "synth_ring_inclination": 0.2 + (0.1 if i == 5 else 0.0),
            "synth_ring_roll": 0.5 + (0.5 if i == 10 else 0.0),
            "synth_illum_azimuth": -0.4,
            "synth_illum_phase": 0.3
        }
        for i in range(15)
    ]
    
    # Inject outlier in roll at index 10 and inc at index 5
    smooth_temporal_angles(fits, window_size=5)
    
    # Check that outlier is smoothed out by rolling median
    assert np.abs(fits[5]["synth_ring_inclination"] - 0.2) < 1e-4
    assert np.abs(fits[10]["synth_ring_roll"] - 0.5) < 1e-4

    # Test circular-topology wrapping/unwrapping near +/- pi
    # Scenario A: crossing pi (3.0 -> 3.1 -> -3.1 -> -3.0)
    crossing_fits = [
        {
            "synth_ring_inclination": 0.2,
            "synth_ring_roll": r,
            "synth_illum_azimuth": r,
            "synth_illum_phase": 0.3
        }
        for r in [3.0, 3.1, -3.1, -3.0]
    ]
    smooth_temporal_angles(crossing_fits, window_size=3)
    expected_roll = [3.05, 3.1, -3.1, -3.05]
    for idx, f in enumerate(crossing_fits):
        assert np.abs(f["synth_ring_roll"] - expected_roll[idx]) < 1e-4
        assert np.abs(f["synth_illum_azimuth"] - expected_roll[idx]) < 1e-4

    # Scenario B: alternating near +/- pi (noise/outliers)
    noise_fits = [
        {
            "synth_ring_inclination": 0.2,
            "synth_ring_roll": 3.14 if i % 2 == 0 else -3.14,
            "synth_illum_azimuth": 0.0,
            "synth_illum_phase": 0.3
        }
        for i in range(10)
    ]
    smooth_temporal_angles(noise_fits, window_size=5)
    # Check that all smoothed roll values are close to +/- pi (no 0.0 artifacts)
    for f in noise_fits:
        # Distance to pi on the circle is min(|val - pi|, |val + pi|)
        dist_to_pi = min(np.abs(f["synth_ring_roll"] - np.pi), np.abs(f["synth_ring_roll"] + np.pi))
        assert dist_to_pi < 0.015


def test_truncation_penalty():
    from voyager_flyby.synthesis import evaluate_synthesis_fit
    
    # Create simple dummy crop and gradients
    crop = np.zeros((100, 100))
    gx = np.zeros((100, 100))
    gy = np.zeros((100, 100))
    
    # 1. Fully open crop parameters
    # [x_c, y_c, R, ring_inc, ring_roll, illum_azimuth, illum_phase, t_left, t_right, t_top, t_bottom]
    open_params = [50.0, 50.0, 20.0, 0.0, 0.0, 0.0, 0.0, 0.0, 100.0, 0.0, 100.0]
    
    # 2. Shrunken crop parameters (cropped inward by 10 pixels on each side)
    shrun_params = [50.0, 50.0, 20.0, 0.0, 0.0, 0.0, 0.0, 10.0, 90.0, 10.0, 90.0]
    
    # Evaluate fits
    loss_open = evaluate_synthesis_fit(open_params, crop, gx, gy)
    loss_shrun = evaluate_synthesis_fit(shrun_params, crop, gx, gy)
    
    # Fully open has 0 penalty
    assert np.abs(loss_open) < 1e-6
    
    # Shrun has a positive penalty:
    # 15 * ((10/100)**2 + ((100-90)/100)**2 + (10/100)**2 + ((100-90)/100)**2)
    # = 15 * (0.01 + 0.01 + 0.01 + 0.01) = 15 * 0.04 = 0.60
    assert np.abs(loss_shrun - 0.60) < 1e-4


def test_grid_sweep_and_history():
    # Generate a simple synthetic image
    width, height = 100, 100
    R_gt = 20.0
    xc_gt, yc_gt = 50.0, 50.0
    gt_params = [xc_gt, yc_gt, R_gt, 0.2, 0.1, 0.1, 0.3, 0.0, 100.0, 0.0, 100.0]
    img = render_saturn_model(gt_params, width, height)
    
    # Fit with return_history=True
    fit, history = fit_synthesis_to_frame(img, xc_gt - 1.0, yc_gt + 1.0, R_gt + 0.5, return_history=True)
    
    assert fit is not None
    assert history is not None
    
    # Check that grid search evaluated exactly 18 roll/inclination combinations
    assert "grid_results" in history
    assert len(history["grid_results"]) == 18
    
    # Verify that grid results log structure is correct
    for entry in history["grid_results"]:
        assert "roll" in entry
        assert "inc" in entry
        assert "loss" in entry
        
    # Check that iteration history has been tracked
    assert "iteration_history" in history
    assert len(history["iteration_history"]) > 0
    for step in history["iteration_history"]:
        assert "params" in step
        assert len(step["params"]) == 11
        assert "loss" in step


def test_evaluation_cache_functionality():
    crop = np.zeros((50, 50))
    gx = np.zeros((50, 50))
    gy = np.zeros((50, 50))
    
    from voyager_flyby.synthesis import evaluate_synthesis_fit
    cache = {"last_xk": None, "last_loss": None}
    params = [25.0, 25.0, 10.0, 0.2, 0.1, 0.1, 0.3, 0.0, 50.0, 0.0, 50.0]
    
    loss = evaluate_synthesis_fit(params, crop, gx, gy, evaluation_cache=cache)
    assert cache["last_xk"] is not None
    assert np.allclose(cache["last_xk"], params)
    assert cache["last_loss"] == loss

    from voyager_flyby.synthesis import evaluate_synthesis_fit_3d
    cache_3d = {"last_xk": None, "last_loss": None, "last_params_exact": None}
    params_3d = [10.0, 0.1, 0.1, 0.0, 50.0, 0.0, 50.0, 0.2, 0.3]
    real_mag_zero = np.zeros((50, 50), dtype=np.float32)
    
    loss_3d = evaluate_synthesis_fit_3d(params_3d, None, crop, gx, gy, real_mag_zero, evaluation_cache=cache_3d)
    assert cache_3d["last_xk"] is not None
    assert np.allclose(cache_3d["last_xk"], params_3d)
    assert cache_3d["last_loss"] == loss_3d
    assert cache_3d["last_params_exact"] is not None


def test_pass1_center_pre_alignment():
    width, height = 100, 100
    R_gt = 20.0
    xc_gt, yc_gt = 58.0, 43.0
    gt_params = [xc_gt, yc_gt, R_gt, 0.2, 0.1, 0.1, 0.3, 0.0, 100.0, 0.0, 100.0]
    img = render_saturn_model(gt_params, width, height)
    
    fit, history = fit_synthesis_to_frame(img, 50.0, 50.0, R_gt, return_history=True)
    assert fit is not None
    assert np.abs(fit["synth_center_x"] - xc_gt) < 1.5
    assert np.abs(fit["synth_center_y"] - yc_gt) < 1.5


