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
