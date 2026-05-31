"""
Configuration module for the Voyager Flyby pipeline.
This file holds all tunable parameters, flags, and magic numbers.
"""

from datetime import datetime, timezone

# =============================================================================
# General & Pipeline
# =============================================================================

# Whether to annotate the exported image with the image number.
# Used in: src/voyager_flyby/pipeline.py (export_centered_normalized_images_for_display)
ANNOTATE_IMAGE_NUMBER = True

# Minimum database size to consider ingestion complete and skip the ingestion phase.
# Used in: src/voyager_flyby/pipeline.py (should_skip_ingest)
INGESTION_MIN_DB_SIZE = 14000

# Padding to add around the image when exporting for display/ffmpeg (pixels).
# Used in: src/voyager_flyby/pipeline.py (export_centered_normalized_images_for_display)
EXPORT_PADDING_PX = 1000

# Text color (RGB) and position (X, Y) for the image annotation.
# Used in: src/voyager_flyby/pipeline.py (export_centered_normalized_images_for_display)
ANNOTATE_TEXT_COLOR = (255, 255, 255)
ANNOTATE_TEXT_POSITION = (50, 50)

# Whether to annotate the exported image with the date it was taken.
# Used in: src/voyager_flyby/pipeline.py (export_centered_normalized_images_for_display)
ANNOTATE_IMAGE_DATE = True

# Position for the date annotation (X, Y).
# Used in: src/voyager_flyby/pipeline.py (export_centered_normalized_images_for_display)
ANNOTATE_DATE_POSITION = (50, 120)

# Whether to annotate exported images with Hough circle detection diagnostics
# (circle count, radius std, location std).
# Used in: src/voyager_flyby/pipeline.py (export_centered_normalized_images_for_display)
ANNOTATE_HOUGH_DIAGNOSTICS = True

# Position for the Hough diagnostics annotation (X, Y).
# Used in: src/voyager_flyby/pipeline.py (export_centered_normalized_images_for_display)
ANNOTATE_HOUGH_POSITION = (50, 190)

# =============================================================================
# Temporal Centering / Stabilization
# =============================================================================

# The number of previous frames used to build the reference image for phase correlation.
# Used in: src/voyager_flyby/temporal_centering.py (run_temporal_stabilization_stage)
TEMPORAL_ROLLING_BUFFER_SIZE = 3

# Factor to multiply the predicted radius by to get the width of the extraction crop.
# Used in: src/voyager_flyby/temporal_centering.py (run_temporal_stabilization_stage)
TEMPORAL_CROP_WIDTH_FACTOR = 6.0

# Inner and outer factors for the soft circular mask used in phase correlation.
# Used in: src/voyager_flyby/temporal_centering.py (build_soft_mask)
TEMPORAL_MASK_INNER_FACTOR = 1.2
TEMPORAL_MASK_OUTER_FACTOR = 2.0

# The maximum allowed total shift in pixels before a phase correlation result is rejected.
# Used in: src/voyager_flyby/temporal_centering.py (run_temporal_stabilization_stage)
TEMPORAL_MAX_SHIFT_PX = 1000.0

# The minimum phase correlation response score to accept a shift.
# Used in: src/voyager_flyby/temporal_centering.py (run_temporal_stabilization_stage)
TEMPORAL_MIN_SCORE = 0.01

# =============================================================================
# Centering (Hough Transform)
# =============================================================================

# OpenCV HoughCircles parameters for initial centering (Stage 2.5).
# Used in: src/voyager_flyby/pipeline.py (analyze_target_images_centering)
HOUGH_DP = 1.0
HOUGH_MIN_DIST = 100
HOUGH_PARAM1 = 50
HOUGH_PARAM2 = 30
HOUGH_MIN_RADIUS = 20
HOUGH_MAX_RADIUS = 600

# OpenCV HoughCircles parameters for revised centering (Stage 2.6).
# Used in: src/voyager_flyby/pipeline.py (analyze_target_images_centering_revised)
HOUGH_REVISED_DP = 1.0
HOUGH_REVISED_MIN_DIST = 50
HOUGH_REVISED_PARAM1 = 50
HOUGH_REVISED_PARAM2 = 5

# The radius padding added and subtracted from the predicted radius to bound the Hough search.
# Used in: src/voyager_flyby/pipeline.py (analyze_target_images_centering_revised)
HOUGH_REVISED_RADIUS_PADDING = 35

# =============================================================================
# Radius Tracking Model
# =============================================================================
# Constants for the analytical model R(t) = A / sqrt((t - t0)^2 + B) + CCan
# Used in: src/voyager_flyby/pipeline.py (analyze_target_images_centering_revised)
RADIUS_MODEL_A = 6032.80
RADIUS_MODEL_T0_DAYS = 81.48
RADIUS_MODEL_B = 24.86
RADIUS_MODEL_C = -6.59
RADIUS_MODEL_BASELINE_DATE = datetime(1980, 8, 23, tzinfo=timezone.utc)

# Camera scaling factors used to adjust the predicted radius for Wide Angle images.
# Used in: src/voyager_flyby/pipeline.py (analyze_target_images_centering_revised)
CAMERA_WIDE_ANGLE_SCALE = 0.0037
CAMERA_NARROW_ANGLE_SCALE = 0.0004496

# =============================================================================
# Normalization
# =============================================================================

# The multiplier applied to the radius to determine the inner boundary (Saturn).
# Used in: src/voyager_flyby/normalization.py (normalize_saturn_image)
NORM_SATURN_INNER_FACTOR = 0.85

# The multiplier applied to the radius to determine the outer boundary (background).
# Used in: src/voyager_flyby/normalization.py (normalize_saturn_image)
NORM_BG_OUTER_FACTOR = 2.0

# The percentile of background pixels to use as the black point.
# Used in: src/voyager_flyby/normalization.py (normalize_saturn_image)
NORM_BLACK_PERCENTILE = 98.0

# The percentile of Saturn pixels to use as the white point.
# Used in: src/voyager_flyby/normalization.py (normalize_saturn_image)
NORM_WHITE_PERCENTILE = 99.5

# The value representing invalid/missing data in the imagery.
# Used in: src/voyager_flyby/normalization.py (normalize_saturn_image)
NORM_INVALID_VALUE = 0

# Minimum allowed span between the black point and white point to prevent division by zero.
# Used in: src/voyager_flyby/normalization.py (normalize_saturn_image)
NORM_MIN_SPAN = 1e-6

# =============================================================================
# Flaw Detection
# =============================================================================

# Sensitivity multiplier for statistical outliers (used for row jumps).
# Used in: src/voyager_flyby/flaw_detection.py (calibrate_baseline)
FLAW_K_SENSITIVE = 5.0

# Stricter sensitivity multiplier for broader metrics (like global standard deviation).
# Used in: src/voyager_flyby/flaw_detection.py (calibrate_baseline)
FLAW_K_STRICT = 6.0

# Scale factor to determine the bounding box around Saturn for background calculations.
# Used in: src/voyager_flyby/flaw_detection.py (make_padded_saturn_mask)
FLAW_MASK_SCALE = 2.5

# Threshold above which a pixel is considered "highly clipped" (out of 255).
# Used in: src/voyager_flyby/flaw_detection.py (extract_frame_metrics)
FLAW_HIGH_CLIP = 250

# Threshold below which a pixel is considered "low clipped".
# Used in: src/voyager_flyby/flaw_detection.py (extract_frame_metrics)
FLAW_LOW_CLIP = 2

# Threshold above which a pixel is considered "bright".
# Used in: src/voyager_flyby/flaw_detection.py (extract_frame_metrics)
FLAW_BRIGHT = 220
