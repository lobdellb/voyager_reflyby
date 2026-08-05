"""Runtime configuration for the Voyager flyby pipeline.

The module-level values are intentionally straightforward to override with
``monkeypatch`` in tests. Paths are absolute and share a single repository
root so pipeline code does not depend on the caller's later working directory.
Changing a value does not automatically dirty any pipeline stage.
"""

from datetime import UTC, datetime
from pathlib import Path

# Paths
PROJECT_ROOT = Path.cwd().resolve()
DB_PATH = PROJECT_ROOT / "data/cache/voyager_cache.sqlite"
IMAGES_DIR = PROJECT_ROOT / "data/cache/images"
EXTERNAL_DIR = PROJECT_ROOT / "data/external"
SOURCE_FILES_DIR = PROJECT_ROOT / "source_files"
SATURN_BAD_IMAGES_JSON = PROJECT_ROOT / "data/inputs/saturn_bad_images.json"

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


def validate_config() -> None:
    """Raise ``ValueError`` when coupled runtime settings are inconsistent."""
    if len(INGEST_EXPECTED_SHAPE) != 2 or any(
        type(size) is not int or size <= 0 for size in INGEST_EXPECTED_SHAPE
    ):
        raise ValueError("INGEST_EXPECTED_SHAPE must contain two positive integers")

    if INGEST_EXPECTED_SHAPE != (EXPORT_SOURCE_SIZE, EXPORT_SOURCE_SIZE):
        raise ValueError("EXPORT_SOURCE_SIZE must match both ingest dimensions")

    if (
        len(NORMALIZE_PERCENTILES) != 2
        or not 0 <= NORMALIZE_PERCENTILES[0] < NORMALIZE_PERCENTILES[1] <= 100
    ):
        raise ValueError("NORMALIZE_PERCENTILES must satisfy 0 <= low < high <= 100")

    if type(NORMALIZE_BORDER_MARGIN_PX) is not int or NORMALIZE_BORDER_MARGIN_PX < 0:
        raise ValueError("NORMALIZE_BORDER_MARGIN_PX must be a non-negative integer")
    if any(2 * NORMALIZE_BORDER_MARGIN_PX >= size for size in INGEST_EXPECTED_SHAPE):
        raise ValueError("NORMALIZE_BORDER_MARGIN_PX leaves an empty image ROI")


validate_config()
