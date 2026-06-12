import numpy as np
import pytest
from voyager_flyby import config
from voyager_flyby.temporal_registration import (
    safe_crop_and_pad,
    build_zscore_intensity,
    build_gradient_magnitude,
    build_signed_gradient,
    build_soft_threshold_mask,
    build_softmax_objectness,
    estimate_best_offset_for_pair
)

def test_safe_crop_and_pad():
    # Create a simple 10x10 image
    img = np.arange(100).reshape((10, 10))
    
    # 1. Standard crop within bounds
    crop = safe_crop_and_pad(img, 2, 6, 3, 7)
    assert crop.shape == (4, 4)
    expected = img[2:6, 3:7]
    np.testing.assert_array_equal(crop, expected)
    
    # 2. Out of bounds crop (requires padding)
    crop_padded = safe_crop_and_pad(img, -2, 3, 8, 12, pad_val=-1)
    assert crop_padded.shape == (5, 4)
    # top_pad = 2, bottom_pad = 0, left_pad = 0, right_pad = 2
    # crop inside bounds: img[0:3, 8:10] which is:
    # [[8, 9],
    #  [18, 19],
    #  [28, 29]]
    # Padded output should have:
    # Row 0, 1: all -1
    # Row 2, 3, 4: columns 0, 1 are crop, columns 2, 3 are -1
    np.testing.assert_array_equal(crop_padded[0:2, :], -1)
    np.testing.assert_array_equal(crop_padded[2:, 2:], -1)
    np.testing.assert_array_equal(crop_padded[2:, 0:2], img[0:3, 8:10])


def test_representations():
    img = np.random.uniform(10, 100, (40, 40))
    
    # 1. Z-scored intensity
    z = build_zscore_intensity(img)
    assert z.shape == img.shape
    assert np.abs(np.mean(z)) < 1e-6
    assert np.abs(np.std(z) - 1.0) < 1e-5
    
    # 2. Gradient magnitude
    g = build_gradient_magnitude(img)
    assert g.shape == img.shape
    assert np.abs(np.mean(g)) < 1e-6
    assert np.abs(np.std(g) - 1.0) < 1e-5
    
    # 3. Signed gradient
    sg = build_signed_gradient(img)
    assert sg.shape == (40, 40, 2)
    assert np.abs(np.mean(sg[..., 0])) < 1e-6
    assert np.abs(np.std(sg[..., 0]) - 1.0) < 1e-5
    assert np.abs(np.mean(sg[..., 1])) < 1e-6
    assert np.abs(np.std(sg[..., 1]) - 1.0) < 1e-5
    
    # 4. Soft threshold mask
    class MockConfig:
        SOFT_THRESHOLD_PERCENTILE = 70
        SOFT_THRESHOLD_SOFTNESS_STD_FRACTION = 0.25
        
    s = build_soft_threshold_mask(img, MockConfig)
    assert s.shape == img.shape
    assert np.abs(np.mean(s)) < 1e-6
    assert np.abs(np.std(s) - 1.0) < 1e-5
    
    # 5. Softmax objectness
    sm = build_softmax_objectness(img)
    assert sm.shape == img.shape
    assert np.abs(np.mean(sm)) < 1e-6
    assert np.abs(np.std(sm) - 1.0) < 1e-5


def test_offset_recovery():
    # Create a reference image with a clear circular object in the middle
    ref_img = np.zeros((100, 100))
    Y, X = np.ogrid[:100, :100]
    # Center circle at (50, 50) with radius 15
    mask = (X - 50)**2 + (Y - 50)**2 <= 15**2
    ref_img[mask] = 100.0
    
    # Create moving image shifted by dx = -3, dy = 5
    # i.e., circle centered at (50 - 3, 50 + 5) = (47, 55)
    mov_img = np.zeros((100, 100))
    mask_mov = (X - 47)**2 + (Y - 55)**2 <= 15**2
    mov_img[mask_mov] = 100.0
    
    class MockConfig:
        TEMPORAL_MATCH_TEMPLATE_SIZE = 40
        TEMPORAL_MATCH_SEARCH_RADIUS_X = 10
        TEMPORAL_MATCH_SEARCH_RADIUS_Y = 10
        USE_CENTER_OF_GRAVITY_PRIOR = False
        SOFT_THRESHOLD_PERCENTILE = 70
        SOFT_THRESHOLD_SOFTNESS_STD_FRACTION = 0.25
        
    # We expect translation offsets:
    # dx = 3, dy = -5 (to shift mov back to ref)
    for obj in ["zscore_intensity", "gradient_magnitude", "signed_gradient", "soft_threshold_mask", "softmax_objectness", "stacked_fusion", "stacked_fusion_v2"]:
        res = estimate_best_offset_for_pair(
            ref_img, mov_img,
            cx_ref=50.0, cy_ref=50.0,
            cx_mov=50.0, cy_mov=50.0,
            objective_name=obj,
            config=MockConfig
        )
        
        assert res["dx"] == 3
        assert res["dy"] == -5
        assert res["score"] > 0.9  # Should have very high correlation
        assert res["score_gap"] > 0.1  # Significant gap
        assert res["is_best_on_search_boundary"] == 0
        assert "roi_bounds" in res

