from datetime import datetime, timezone

UTC = timezone.utc

# Paths
DB_PATH = "data/cache/voyager_cache.sqlite"
IMAGES_DIR = "data/cache/images"
EXTERNAL_DIR = "data/external"
SOURCE_FILES_DIR = "source_files"
SATURN_BAD_IMAGES_JSON = "data/inputs/saturn_bad_images.json"

# Instrument identifiers (PVL INSTRUMENT_NAME values)
INSTRUMENT_NA = "IMAGING SCIENCE SUBSYSTEM - NARROW ANGLE"
INSTRUMENT_WA = "IMAGING SCIENCE SUBSYSTEM - WIDE ANGLE"

# Normalizer
NORMALIZE_PERCENTILES = (1.0, 99.0)
NORMALIZE_BORDER_MARGIN_PX = 20

# Horizons fetch
HORIZONS_CADENCE_MINUTES = 10
HORIZONS_PAD_DAYS = 1
HORIZONS_TARGET_ID = -31  # Voyager 1
HORIZONS_CENTER_ID = 6  # Saturn barycenter

# Export
CAMERA_SWITCH_START = datetime(1980, 11, 1, tzinfo=UTC)
CAMERA_SWITCH_END = datetime(1980, 11, 25, tzinfo=UTC)
EXPORT_SOURCE_SIZE = 1000
EXPORT_CANVAS_SIZE = 2000
EXPORT_FRAMERATE = 30
EXPORT_FFMPEG_ARGS = ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18"]
ANNOTATE_COLOR = (100, 180, 255)  # RGB
ANNOTATE_POS_XY = (10, 10)  # canvas pixels, top-left origin
ANNOTATE_FONT_NAME = "DejaVuSansMono.ttf"
ANNOTATE_FONT_SIZE = 14
