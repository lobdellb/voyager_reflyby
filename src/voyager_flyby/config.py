"""Runtime configuration for the Voyager flyby pipeline."""

from datetime import UTC, datetime

# Paths
DB_PATH = "data/cache/voyager_cache.sqlite"
IMAGES_DIR = "data/cache/images"
EXTERNAL_DIR = "data/external"
SOURCE_FILES_DIR = "source_files"
SATURN_BAD_IMAGES_JSON = "data/inputs/saturn_bad_images.json"
OUTPUT_DIR = "output"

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

# External-service requests
HTTP_TIMEOUT_SECONDS = 60
OPUS_METADATA_URL = "https://opus.pds-rings.seti.org/opus/api/metadata/{opus_id}.json"
OPUS_PLANET_CODES = {
    "JUPITER": "j",
    "SATURN": "s",
    "URANUS": "u",
    "NEPTUNE": "n",
}

# Horizons fetch
HORIZONS_API_URL = "https://ssd.jpl.nasa.gov/api/horizons.api"
HORIZONS_CADENCE_MINUTES = 10
HORIZONS_PAD_DAYS = 1
HORIZONS_TARGET_ID = -31
HORIZONS_CENTER_ID = 6
# Stay comfortably below the Horizons API's 90,024-line response ceiling.
HORIZONS_MAX_ROWS_PER_REQUEST = 80_000

# Export
CAMERA_SWITCH_START = datetime(1980, 11, 1, tzinfo=UTC)
CAMERA_SWITCH_END = datetime(1980, 11, 25, tzinfo=UTC)
EXPORT_SOURCE_SIZE = 1000
EXPORT_CANVAS_SIZE = 2000
EXPORT_FRAMERATE = 30
EXPORT_PNG_COMPRESS_LEVEL = 1
EXPORT_FFMPEG_ARGS = ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18"]
ANNOTATE_COLOR = (100, 180, 255)
ANNOTATE_POS_XY = (10, 10)
ANNOTATE_FONT_NAME = "DejaVuSansMono.ttf"
ANNOTATE_FONT_SIZE = 14

# Diagnostic notebooks
NOTEBOOK_SAMPLE_SIZE = 16
