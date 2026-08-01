"""All runtime tunables for the Voyager flyby pipeline."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

# Paths (relative to repo root unless absolute)
REPO_ROOT = Path(__file__).resolve().parents[2]
DB_PATH = REPO_ROOT / "data" / "cache" / "voyager_cache.sqlite"
IMAGES_DIR = REPO_ROOT / "data" / "cache" / "images"
EXTERNAL_DIR = REPO_ROOT / "data" / "external"
SOURCE_FILES_DIR = REPO_ROOT / "source_files"
SATURN_BAD_IMAGES_JSON = REPO_ROOT / "data" / "inputs" / "saturn_bad_images.json"
OUTPUT_DIR = REPO_ROOT / "output"

# Instrument identifiers (PVL INSTRUMENT_NAME values)
INSTRUMENT_NA = "IMAGING SCIENCE SUBSYSTEM - NARROW ANGLE"
INSTRUMENT_WA = "IMAGING SCIENCE SUBSYSTEM - WIDE ANGLE"
ISS_INSTRUMENTS = frozenset({INSTRUMENT_NA, INSTRUMENT_WA})

# PVL parsing
# Label values meaning "never recorded"; normalized to None by io/pvl.py.
# Matched case-insensitively after stripping quotes and whitespace.
PVL_UNKNOWN_SENTINELS = ("UNK", "UNKNOWN", "N/A", "NULL")
# Fields whose absence (or sentinel value) on a DATA/ GEOMED label fails ingest.
PVL_REQUIRED_FIELDS = ("PRODUCT_ID", "INSTRUMENT_NAME")

# Image geometry
# The shape every usable GEOMED frame must have. Ingest RECORDS deviations;
# QC excludes them (is_expected_shape). Deviation is never an ingest error.
INGEST_EXPECTED_SHAPE = (1000, 1000)

# Normalizer
NORMALIZE_PERCENTILES = (1.0, 99.0)
NORMALIZE_BORDER_MARGIN_PX = 20

# Horizons fetch
HORIZONS_CADENCE_MINUTES = 10
HORIZONS_PAD_DAYS = 1
HORIZONS_TARGET_ID = -31  # Voyager 1
HORIZONS_CENTER_ID = 6  # Saturn barycenter
HORIZONS_API_URL = "https://ssd.jpl.nasa.gov/api/horizons.api"

# OPUS API (PDS Ring-Moon Systems Node)
OPUS_API_BASE = "https://opus.pds-rings.seti.org/opus/api"

# Export
CAMERA_SWITCH_START = datetime(1980, 11, 1, tzinfo=UTC)
CAMERA_SWITCH_END = datetime(1980, 11, 25, tzinfo=UTC)
EXPORT_SOURCE_SIZE = 1000  # must equal INGEST_EXPECTED_SHAPE; QC guarantees it
EXPORT_CANVAS_SIZE = 2000
EXPORT_FRAMERATE = 30
EXPORT_FFMPEG_ARGS = ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18"]
ANNOTATE_COLOR = (100, 180, 255)  # RGB
ANNOTATE_POS_XY = (10, 10)  # canvas pixels, top-left origin
ANNOTATE_FONT_NAME = "DejaVuSansMono.ttf"
ANNOTATE_FONT_SIZE = 14
ANNOTATE_FONT_SEARCH_PATHS = (
    Path("/usr/share/fonts/truetype/dejavu"),
    Path("/usr/share/fonts/TTF"),
    Path("/usr/share/fonts/truetype"),
    Path("/System/Library/Fonts"),
)
