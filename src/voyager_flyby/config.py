"""All runtime tunables for the pipeline.

Rule: if it's tunable, it belongs here, not scattered across modules.

Changing a value that a stage's outputs depend on does NOT auto-dirty that
stage; the operator dirties explicitly (e.g. `inv mark-dirty normalize` after
editing NORMALIZE_PERCENTILES).
"""

from datetime import UTC, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

# Paths
DB_PATH = REPO_ROOT / "data/cache/voyager_cache.sqlite"
IMAGES_DIR = REPO_ROOT / "data/cache/images"
EXTERNAL_DIR = REPO_ROOT / "data/external"
SOURCE_FILES_DIR = REPO_ROOT / "source_files"
SATURN_BAD_IMAGES_JSON = REPO_ROOT / "data/inputs/saturn_bad_images.json"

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

# SPICE geometry
SPICE_DIR = EXTERNAL_DIR / "spice"
SPICE_NAIF_BASE = "https://naif.jpl.nasa.gov/pub/naif"
# URL paths relative to SPICE_NAIF_BASE; basenames become the local filenames.
SPICE_KERNELS = (
    "VOYAGER/kernels/ck/vg1_sat_qmw_na.bc",
    "VOYAGER/kernels/ck/vg1_sat_qmw_wa.bc",
    "VOYAGER/kernels/spk/Voyager_1.a54206u_V0.2_merged.bsp",
    "VOYAGER/kernels/spk/sat337.bsp",
    "VOYAGER/kernels/sclk/vg100051.tsc",
    "VOYAGER/kernels/ik/vg1_issna_v02.ti",
    "VOYAGER/kernels/ik/vg1_isswa_v01.ti",
    "generic_kernels/spk/planets/de440s.bsp",
    "generic_kernels/lsk/naif0012.tls",
    "generic_kernels/pck/pck00011.tpc",
)

SPICE_SC_ID = -31  # Voyager 1
SPICE_TARGET_ID = 699  # Saturn body centre -- NOT barycenter 6 (see KI-3)
SPICE_SUN_ID = 10
# C-kernel segment ids. NOTE: the *instrument* kernels use -31101/-31102;
# those do not work with ckgp. See turns/3/about_spice.md §6.1.
SPICE_CK_ID = {INSTRUMENT_NA: -31001, INSTRUMENT_WA: -31002}
SPICE_ABCORR = "LT+S"  # light time + stellar aberration: where it *appears*
SPICE_REF_FRAME = "J2000"
SPICE_SATURN_FRAME = "IAU_SATURN"
# Wide tolerance + a stored pointing_dt_s beats a tight one: nothing is
# discarded and the threshold can be tightened later in a query (KI-7).
SPICE_CK_TOLERANCE_SEC = 800.0
# Assumed GEOMED optical axis. UNTESTED assumption, not a verified fact --
# any real offset is buried inside the ~30 px SEDR error (about_spice.md §5.2).
SPICE_OPTICAL_AXIS_COL = 499.5
SPICE_OPTICAL_AXIS_ROW = 499.5
# Freshness buckets for the coverage report, seconds.
SPICE_FRESH_SEC = 2.0
SPICE_NEAR_SEC = 60.0
# Ring radii for notebook overlays only (C/B inner, B/A gap, A outer), km.
SPICE_RING_RADII_KM = (74500.0, 117580.0, 136775.0)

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
