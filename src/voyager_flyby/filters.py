"""
filters.py

Centralized SQL WHERE clauses for filtering images at each pipeline stage.
"""

# Base Filters
TARGET_FILTER_SQL = "( (m.START_TIME >= '1980-10-20' AND m.START_TIME < '1980-12-01' AND m.instrument_name LIKE '%WIDE ANGLE%') OR ((m.START_TIME < '1980-10-20' OR m.START_TIME >= '1980-12-01') AND m.instrument_name NOT LIKE '%WIDE ANGLE%') )"

IS_TARGET_SQL = "m.is_target = 1"
NOT_FLAGGED_BAD_SQL = "(a.flagged_bad IS NULL OR a.flagged_bad = 0)"
HAS_PICKLE_SQL = "m.pickle_path IS NOT NULL"

# Composite Base Filters
BASE_TARGET_SQL = f"{IS_TARGET_SQL} AND {TARGET_FILTER_SQL}"
VALID_IMAGE_SQL = f"{BASE_TARGET_SQL} AND {NOT_FLAGGED_BAD_SQL}"
VALID_IMAGE_WITH_PICKLE_SQL = f"{VALID_IMAGE_SQL} AND {HAS_PICKLE_SQL}"

# ---------------------------------------------------------
# Pipeline Stage Specific Filters
# ---------------------------------------------------------

# Which images in a specific archive need to be extracted (Pass 2)
# Requires parameterized input for m.archive = ?
FILTER_WANTED_IMAGES = f"m.archive = ? AND {BASE_TARGET_SQL} AND m.pickle_path IS NULL"

# Global check for any missing .pkl extractions
FILTER_MISSING_PICKLES = f"{BASE_TARGET_SQL} AND m.pickle_path IS NULL"

# All valid target images in chronological order (export / final passes)
FILTER_ORDERED_TARGET_IMAGES = f"{VALID_IMAGE_SQL}"
