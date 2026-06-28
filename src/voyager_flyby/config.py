"""
Configuration module for the Voyager Flyby pipeline.
All tunable parameters, flags, and magic numbers live here.
"""

# =============================================================================
# General & Pipeline
# =============================================================================

# Minimum database size to consider ingestion complete and skip the ingestion phase.
INGESTION_MIN_DB_SIZE = 14000

# Padding to add around the image when exporting for display/ffmpeg (pixels).
EXPORT_PADDING_PX = 1000

# =============================================================================
# Export Annotation
# =============================================================================

ANNOTATE_IMAGE_NUMBER = True
ANNOTATE_IMAGE_DATE = True
ANNOTATE_TEXT_COLOR = (255, 255, 255)
ANNOTATE_TEXT_POSITION = (50, 50)
ANNOTATE_DATE_POSITION = (50, 120)

# =============================================================================
# Centering (Hough Transform — Stage 2.5)
# =============================================================================

HOUGH_DP = 1.0
HOUGH_MIN_DIST = 100
HOUGH_PARAM1 = 50
HOUGH_PARAM2 = 30
HOUGH_MIN_RADIUS = 20
HOUGH_MAX_RADIUS = 600

# =============================================================================
# Temporal Registration
# =============================================================================

TEMPORAL_MATCH_SEARCH_RADIUS_X = 200
TEMPORAL_MATCH_SEARCH_RADIUS_Y = 200
USE_CENTER_OF_GRAVITY_PRIOR = True

# Soft threshold parameters
SOFT_THRESHOLD_PERCENTILE = 70
SOFT_THRESHOLD_SOFTNESS_STD_FRACTION = 0.25

# =============================================================================
# Spring Stabilization
# =============================================================================

SPRING_STABILIZATION_OBJECTIVE = "stacked_fusion"
SPRING_K = 0.05
SPRING_MAX_STEP_SIZE = 15.0
SPRING_ANNOTATE_DIAGNOSTICS = True
SPRING_DISCONTINUITY_THRESHOLD = 1000000.0


# =============================================================================
# Analysis by Synthesis
# =============================================================================

SYNTHESIS_RING_INNER_RATIO = 1.11
SYNTHESIS_RING_OUTER_RATIO = 2.27
SYNTHESIS_ROI_PADDING_RATIO = 2.5
SYNTHESIS_AMBIENT_LIGHT = 0.05
SYNTHESIS_ZNCC_WEIGHT = 0.5




