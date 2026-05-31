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
