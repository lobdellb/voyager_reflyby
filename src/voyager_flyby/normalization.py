import numpy as np

def normalize_saturn_image(
    img,
    cx,
    cy,
    r,
    saturn_inner_factor=0.85,
    background_outer_factor=2.0,
    black_percentile=98.0,
    white_percentile=99.5,
    invalid_value=0,
    min_span=1e-6,
):
    """
    Implement a masked robust linear contrast stretch for grayscale Voyager Saturn images.
    """
    H, W = img.shape
    y, x = np.ogrid[:H, :W]
    dist = np.sqrt((x - cx)**2 + (y - cy)**2)
    
    # Masks
    saturn_mask = dist <= (saturn_inner_factor * r)
    background_mask = dist >= (background_outer_factor * r)
    
    # Valid pixels
    img_valid = (img != invalid_value)
    
    saturn_valid_mask = saturn_mask & img_valid
    background_valid_mask = background_mask & img_valid
    
    # Statistics
    saturn_pixels = img[saturn_valid_mask]
    background_pixels = img[background_valid_mask]
    
    n_saturn = len(saturn_pixels)
    n_bg = len(background_pixels)
    
    if n_saturn < 100 or n_bg < 100:
        # Fallback or strict fail if too few valid pixels
        return None, None, None, n_saturn, n_bg
        
    black_point = float(np.percentile(background_pixels, black_percentile))
    white_point = float(np.percentile(saturn_pixels, white_percentile))
    
    if white_point <= black_point:
        # Enforce minimum span directly via scale_span logic below, or override here
        pass
        
    scale_span = max(white_point - black_point, min_span)
    
    normalized = np.clip((img.astype(float) - black_point) / scale_span, 0.0, 1.0)
    
    return normalized, black_point, white_point, n_saturn, n_bg
