"""Runtime configuration for the Voyager flyby pipeline.

Relative paths are intentionally resolved from the repository working directory.
Tests and callers can replace them through function arguments or monkeypatching.
"""

from datetime import UTC, datetime
from pathlib import Path

# Paths
DB_PATH = Path("data/cache/voyager_cache.sqlite")
IMAGES_DIR = Path("data/cache/images")
EXTERNAL_DIR = Path("data/external")
SOURCE_FILES_DIR = Path("source_files")
SATURN_BAD_IMAGES_JSON = Path("data/inputs/saturn_bad_images.json")
OUTPUT_DIR = Path("output")

# Instrument identifiers (PVL INSTRUMENT_NAME values)
INSTRUMENT_NA = "IMAGING SCIENCE SUBSYSTEM - NARROW ANGLE"
INSTRUMENT_WA = "IMAGING SCIENCE SUBSYSTEM - WIDE ANGLE"

# PVL parsing
PVL_UNKNOWN_SENTINELS = ("UNK", "UNKNOWN", "N/A", "NULL")
PVL_REQUIRED_FIELDS = ("PRODUCT_ID", "INSTRUMENT_NAME")

# Image geometry
INGEST_EXPECTED_SHAPE = (1000, 1000)

# Normalizer
NORMALIZE_PERCENTILES = (1.0, 99.0)
NORMALIZE_BORDER_MARGIN_PX = 20

# Horizons fetch
HORIZONS_CADENCE_MINUTES = 10
HORIZONS_PAD_DAYS = 1
HORIZONS_TARGET_ID = -31
HORIZONS_CENTER_ID = 6

# Export
CAMERA_SWITCH_START = datetime(1980, 11, 1, tzinfo=UTC)
CAMERA_SWITCH_END = datetime(1980, 11, 25, tzinfo=UTC)
EXPORT_SOURCE_SIZE = 1000
EXPORT_CANVAS_SIZE = 2000
EXPORT_FRAMERATE = 30
EXPORT_FFMPEG_ARGS = ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18"]
ANNOTATE_COLOR = (100, 180, 255)
ANNOTATE_POS_XY = (10, 10)
ANNOTATE_FONT_NAME = "DejaVuSansMono.ttf"
ANNOTATE_FONT_SIZE = 14
