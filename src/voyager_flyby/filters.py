"""
filters.py

This module contains centralized SQL WHERE clauses used for filtering images
at various stages of the Voyager processing pipeline.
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

# For determining which images in a specific archive need to be extracted (.pkl generated)
# Note: Requires parameterized input for m.archive = ?
FILTER_WANTED_IMAGES = f"m.archive = ? AND {BASE_TARGET_SQL} AND m.pickle_path IS NULL"

# Global check for any missing .pkl extractions
FILTER_MISSING_PICKLES = f"{BASE_TARGET_SQL} AND m.pickle_path IS NULL"

# First-pass centering (Note: intentionally omits TARGET_FILTER_SQL based on original logic)
FILTER_UNPROCESSED_CENTERING = f"{IS_TARGET_SQL} AND {HAS_PICKLE_SQL} AND (a.saturn_center_x IS NULL OR a.dirty_centering = 1) AND {NOT_FLAGGED_BAD_SQL}"

# Second-pass (revised) centering
FILTER_UNPROCESSED_REVISED_CENTERING = f"{VALID_IMAGE_WITH_PICKLE_SQL} AND (a.revised_saturn_center_x IS NULL OR a.dirty_centering_revised = 1)"

# Histogram generation
FILTER_UNPROCESSED_HISTOGRAMS = f"{VALID_IMAGE_WITH_PICKLE_SQL} AND a.revised_saturn_center_x IS NOT NULL AND (NOT EXISTS (SELECT 1 FROM image_histograms WHERE img_member = m.img_member) OR a.dirty_histograms = 1)"

# Normalization parameters calculation
FILTER_UNPROCESSED_NORMALIZATION = f"{VALID_IMAGE_WITH_PICKLE_SQL} AND a.revised_saturn_center_x IS NOT NULL AND (a.norm_black_point IS NULL OR a.dirty_normalization = 1)"

# Quality metrics calculation
FILTER_UNPROCESSED_QUALITY = f"{VALID_IMAGE_WITH_PICKLE_SQL} AND a.quality_label IS NULL"

# Temporal centering / stabilization
FILTER_TEMPORAL_CENTERING = f"{VALID_IMAGE_WITH_PICKLE_SQL} AND a.revised_saturn_center_x IS NOT NULL AND (a.temporal_center_x IS NULL OR a.dirty_temporal_stabilization = 1)"

# Temporal-center normalization: images where temporal stabilization accepted a result
# but temporal_norm_black_point has not yet been computed (or is marked dirty).
# Uses revised_saturn_radius because temporal stabilization refines position only, not radius.
FILTER_UNPROCESSED_TEMPORAL_NORMALIZATION = (
    f"{VALID_IMAGE_WITH_PICKLE_SQL}"
    f" AND a.temporal_accepted = 1"
    f" AND a.revised_saturn_radius IS NOT NULL AND a.revised_saturn_radius > 0"
    f" AND (a.temporal_norm_black_point IS NULL OR a.dirty_temporal_normalization = 1)"
)

# Retrieve all valid ordered target images (e.g. for final processing passes)
FILTER_ORDERED_TARGET_IMAGES = f"{VALID_IMAGE_SQL}"
