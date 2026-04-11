import numpy as np
from pathlib import Path
from PIL import Image
import pytest

from voyager_flyby.flaw_detection import (
    mad,
    valid_saturn_geometry,
    make_padded_saturn_mask,
    extract_frame_metrics,
    calibrate_baseline,
    detect_flaws,
    render_labeled_frame
)

def test_mad():
    arr = np.array([1, 1, 2, 2, 4, 6, 9])
    # med = 2, abs diff = [1, 1, 0, 0, 2, 4, 7] -> sorted [0, 0, 1, 1, 2, 4, 7] -> median 1
    assert mad(arr) == 1.0
    
    arr2d = np.array([
        [1, 1, 2],
        [2, 4, 6],
        [6, 9, 12]
    ])
    # med axis=0: [2, 4, 6]
    # abs diff axis=0: 
    # [abs(1-2), abs(1-4), abs(2-6)] -> [1, 3, 4]
    # [abs(2-2), abs(4-4), abs(6-6)] -> [0, 0, 0]
    # [abs(6-2), abs(9-4), abs(12-6)] -> [4, 5, 6]
    # medians of cols in abs diff: [1, 3, 4]
    m_axis0 = mad(arr2d, axis=0)
    assert np.all(m_axis0 == [1.0, 3.0, 4.0])

def test_valid_saturn_geometry():
    shape = (800, 800)
    assert valid_saturn_geometry(400, 400, 100, shape) is True
    assert valid_saturn_geometry(None, 400, 100, shape) is False
    assert valid_saturn_geometry(400, 400, 0, shape) is False
    assert valid_saturn_geometry(-10, 400, 100, shape) is False
    assert valid_saturn_geometry(400, 400, 5, shape) is False  # r < 10
    assert valid_saturn_geometry(400, 400, 2000, shape) is False  # r > shape[0]*2

def test_make_padded_saturn_mask():
    shape = (10, 10)
    mask = make_padded_saturn_mask(shape, cx=5, cy=5, r=1, scale=2.5)
    assert mask.shape == (10, 10)
    assert mask[5, 5] is np.True_  # Center is in the mask
    assert mask[0, 0] is np.False_  # Corner is way too far (dist^2 = 50 vs max dist^2 = 6.25)
    
    # distance to (3,5) is 2 <= 2.5 -> True
    assert mask[5, 3] is np.True_
    # distance to (2,5) is 3 > 2.5 -> False
    assert mask[5, 2] is np.False_

def test_extract_frame_metrics_no_saturn():
    img = np.zeros((10, 10), dtype=np.uint8)
    img[0, :] = 250  # Top row is bright
    
    metrics = extract_frame_metrics(img)
    
    assert 'row_mean' in metrics
    assert metrics['row_mean'] == [250.0] + [0.0]*9
    
    assert 'row_diff' in metrics
    assert metrics['row_diff'] == [250.0] + [0.0]*8
    
    assert metrics['row_jump_max'] == 250.0
    
    # 10% are 250, 90% are 0.
    # 99th percentile of [10x250, 90x0] is 250
    # 1st percentile is 0
    assert metrics['robust_range'] == 250.0
    
    # 10 values >= 250 -> 0.1
    assert metrics['high_clip_frac'] == 0.1
    
    # 90 values <= 2 -> 0.9
    assert metrics['low_clip_frac'] == 0.9
    
    # 10 values >= 220 -> 0.1
    assert metrics['bright_frac'] == 0.1
    
    assert metrics['background_bright_frac'] is None
    assert metrics['saturn_robust_range'] is None

def test_extract_frame_metrics_with_saturn():
    img = np.zeros((100, 100), dtype=np.uint8)
    # create a bright saturn in center
    cx, cy, r = 50, 50, 15
    # The mask pad scale is 2.5, so radius is 37.5
    # Let's put a bright spot at the center
    img[45:55, 45:55] = 255
    # And a bright spot outside (top corner)
    img[0:10, 0:10] = 255
    
    metrics = extract_frame_metrics(img, saturn_geom=(cx, cy, r))
    
    assert metrics['background_bright_frac'] is not None
    assert metrics['saturn_robust_range'] is not None

    # Saturn region at least has 0 and 255, robust range should be around 255
    assert metrics['saturn_robust_range'] > 250.0
    
    # Background has some bright spots
    assert metrics['background_bright_frac'] > 0.0

def test_calibrate_baseline():
    img1 = np.zeros((10, 10), dtype=np.uint8)
    img1[0, :] = 50
    img2 = np.zeros((10, 10), dtype=np.uint8)
    img2[0, :] = 50
    img3 = np.zeros((10, 10), dtype=np.uint8)
    img3[0, :] = 50
    
    baseline = calibrate_baseline([img1, img2, img3])
    
    assert 'row_mean_median' in baseline
    assert 'jump_threshold' in baseline
    
    thresholds = baseline['thresholds']
    assert 'row_structure_z' in thresholds
    assert 'global_std_low' in thresholds
    assert 'robust_range_low' in thresholds
    assert 'bright_frac_high' in thresholds

def test_detect_flaws():
    # Make baseline with "normal" dark images with some small noise
    np.random.seed(42)
    cal_frames = [np.random.randint(10, 30, (20, 20)).astype(np.uint8) for _ in range(5)]
    baseline = calibrate_baseline(cal_frames)
    
    # 1. Test a good frame (similar to calibration)
    good_img = np.random.randint(10, 30, (20, 20)).astype(np.uint8)
    label, reasons, m = detect_flaws(good_img, baseline)
    assert label == "good"
    assert len(reasons) == 0
    
    # 2. Test a bright noise frame
    bright_img = good_img.copy()
    bright_img[10:] = 240
    label, reasons, m = detect_flaws(bright_img, baseline)
    assert label == "bad"
    assert "global_bright_noise" in reasons
    
    # 3. Test horizontal jump
    jump_img = good_img.copy()
    jump_img[5, :] = 100  # single bright row
    label, reasons, m = detect_flaws(jump_img, baseline)
    assert label == "bad"
    
    # 4. Test flat frame
    flat_img = np.full((20, 20), 15, dtype=np.uint8)
    label, reasons, m = detect_flaws(flat_img, baseline)
    assert label == "bad"
    assert "flat_frame" in reasons

def test_render_labeled_frame(tmp_path):
    img = np.ones((100, 100), dtype=np.uint16) * 100
    out_file = tmp_path / "labeled_1.png"
    
    res_path = render_labeled_frame(img, "good", [], out_file)
    assert Path(res_path).exists()
    
    # Check that saving worked and basic size is expected
    pil_img = Image.open(res_path)
    assert pil_img.size == (100, 100)
    
    out_file2 = tmp_path / "labeled_2.png"
    res_path2 = render_labeled_frame(img, "bad", ["horizontal_jump"], out_file2)
    assert Path(res_path2).exists()
