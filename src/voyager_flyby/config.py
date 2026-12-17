"""All runtime tunables for the pipeline.

Rule: if it's tunable, it belongs here, not scattered across modules.

Changing a value that a stage's outputs depend on does NOT auto-dirty that
stage; the operator dirties explicitly (e.g. `inv mark-dirty normalize` after
editing NORMALIZE_PERCENTILES).
"""

import math
from datetime import UTC, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

# Paths
DB_PATH = REPO_ROOT / "data/cache/voyager_cache.sqlite"
IMAGES_DIR = REPO_ROOT / "data/cache/images"
EXTERNAL_DIR = REPO_ROOT / "data/external"
SOURCE_FILES_DIR = REPO_ROOT / "source_files"
# The hand review's verdict, reason and note for every frame that has been
# looked at. Read by qc, which flags `verdict == "bad"`; a product absent from
# the file is not flagged. This is the single quality input -- it replaced the
# reasonless `saturn_bad_images.json` in turn 11 (KI-17), and the dwell section
# replaced `passthrough_images.json` (KI-13). Neither file exists any more.
IMAGE_QUALITY_LABELS_JSON = REPO_ROOT / "data/inputs/image_quality_labels.json"
# Frames marked bad in the annotation tool (turn 40), one entry per frame with when it
# was marked. Written by the tool; `qc` flags each marked frame bad (`KI-67`, `KI-68`).
MARKED_BAD_JSON = REPO_ROOT / "data/inputs/marked_bad.json"
# Which dwell-flagged frames actually appear in the video, and for how long.
DWELL_SEQUENCE_JSON = REPO_ROOT / "data/inputs/dwell_sequence.json"
# How each grey dwell still looks: the menu of hand-picked grey stills, and per
# still a black point, a white point and one global curve (`tone.py`, turn 46).
# Written by `inv tune-dwell`; read by both exports at render time.
DWELL_GREY_TUNING_JSON = REPO_ROOT / "data/inputs/dwell_grey_tuning.json"
# How long a dwell still is held, unless its entry overrides it. There is no
# budget for the section as a whole: it lasts this long times however many
# stills are enabled.
DWELL_HOLD_SECONDS = 3.0
# The timelapse stops between these two frames and the dwell stills play instead.
# Both endpoints are themselves rendered as video; only what lies strictly
# between them is replaced. Chosen by eye from an export -- see turns/11/brief.md.
DWELL_WINDOW_START = datetime(1980, 11, 12, 9, 55, 46, tzinfo=UTC)  # C3492646_GEOMED
DWELL_WINDOW_END = datetime(1980, 11, 15, 8, 19, 47, tzinfo=UTC)  # C3501443_GEOMED
# `inv dwell-runs` (turn 44): dwell candidates split into runs of consecutive
# shots wherever the camera changes or the gap exceeds this. Measured over the
# 109 candidates, gaps are <= 12.8 min or >= 16 min.
DWELL_RUN_MAX_GAP_S = 15 * 60
# A colour still's channels must be aimed within this of its first frame, by
# the shift of Saturn's predicted position (source px on the 1000 px frame).
DWELL_COLOUR_MAX_AIM_PX = 250.0
# Each channel is then aligned to the reference by ECC (the pointing is good to
# only ~5-20 px). A channel whose fit is weaker than this, or that would move
# further than this (canvas px at 1000), is left out of the still.
DWELL_COLOUR_MIN_ECC = 0.94
DWELL_COLOUR_MAX_CORRECTION_PX = 60.0

# Instrument identifiers (PVL INSTRUMENT_NAME values)
INSTRUMENT_NA = "IMAGING SCIENCE SUBSYSTEM - NARROW ANGLE"
INSTRUMENT_WA = "IMAGING SCIENCE SUBSYSTEM - WIDE ANGLE"

# GEOMED plate scales, deg/px, from PVL IMAGE.HORIZONTAL_PIXEL_FOV. These are
# the resampled 1000x1000 grid values and differ from the instrument kernels'
# nominal raw-frame FOVs (0.424 / 3.169 deg) -- use these. Per-image code should
# still read the value from pvl_json; these constants are for the scale
# schedule, which needs canonical per-camera values.
PLATE_SCALE_NA = 0.0004496
PLATE_SCALE_WA = 0.00337

# Normalizer
NORMALIZE_PERCENTILES = (1.0, 99.0)
NORMALIZE_BORDER_MARGIN_PX = 20

# Pixels at or below this are treated as absent data rather than scene, and are
# excluded from the percentiles. Regions the camera never delivered -- lost
# telemetry (KI-25) or the part of the vidicon that was never read out (KI-27)
# -- reach GEOMED as a dark-current frame subtracted from zeros, so they carry a
# negative pedestal and capture p01, relevelling the whole frame.
#
# The value is an empirical claim about this dataset, which is why it is a dial:
# calibration removes the dark current so healthy sky medians sit within a few
# DN of zero, while measured pedestals run -42 to -512 (p10/p50/p90 =
# -253/-103/-42). -40 sits in that gap. See turns/12/artifact_catalog.md §5.
NORMALIZE_PEDESTAL_FLOOR_DN = -40.0

# If the floor would leave less of the ROI than this, it is not applied and the
# unfloored percentiles are used. Guards the frames that are *mostly* pedestal
# (the 25 dc_offset frames) -- a percentile over a handful of pixels is worse
# than the artifact. Whether such a frame belongs in the film is qc's question.
NORMALIZE_MIN_ROI_FRACTION = 0.05

# The white point is taken inside Saturn's predicted disc + rings rather than
# over the whole frame, because a whole-frame percentile only means something
# while the subject occupies enough of the frame. At the narrow->wide camera cut
# Saturn drops from 45% of the frame to 0.8% in one step and p99 lands on sky,
# clipping the planet to flat white (KI-12, turns/15/artifact_catalog.md §8).
# 20% of is_used frames have the subject under 1% of the frame.
#
# 2.27 equatorial radii is the A-ring outer edge. The percentile is calibrated,
# not chosen: over 78 frames where the ring system already covers 15-85% of the
# frame, p98 inside the mask reproduces today's whole-frame p99 to a median
# ratio of 1.00, so healthy frames do not move.
NORMALIZE_SUBJECT_RADII = 2.27
NORMALIZE_SUBJECT_PERCENTILE = 98.0
NORMALIZE_SUBJECT_MIN_PX = 2000

# Pointing-contradiction guard (KI-16)
#
# Fires only where the predicted Saturn disc does not touch the frame at all,
# yet the frame holds a bright subject too far from the prediction to be Saturn.
# Thresholds are read off a measured gap, not tuned to a target list: over the
# 36 saturn-centred frames whose disc misses the frame, the broken ones sit at
# 9.3-66.2 radii of offset and the sound ones at 1.2-2.9.
POINTING_CONTRADICTION_BRIGHT_SIGMA = 20.0
POINTING_CONTRADICTION_MIN_BRIGHT_FRACTION = 0.01
# Saturn's A-ring outer edge is 2.27 equatorial radii, so nothing beyond ~3
# radii of the predicted centre can be the planet or its main rings. 5.0 doubles
# that margin and still sits 1.9x below the least-wrong frame the guard catches.
POINTING_CONTRADICTION_MIN_RADII = 5.0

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

# Encounter epochs
CLOSEST_APPROACH = datetime(1980, 11, 12, 23, 46, tzinfo=UTC)

# Export
#
# CAMERA_SWITCH_START only controls the NA->WA switch where it is the binding
# rule -- `DEGRADED_POINTING_WINDOWS` (below) starts 1980-10-29 and pre-empts it
# for everything from there to CAMERA_SWITCH_END's neighbourhood, so moving this
# earlier than that window only pulls in *more* WA before it, never later than
# Oct 29. Originally 1980-11-01 00:00 (a plain regime boundary with no camera
# effect of its own, since the degraded window already forced WA earlier);
# moved to 1980-10-25 21:29:22 in turn 21, by request, to bring the NA->WA
# cutover 450 rendered frames -- 15.0s of finished video at
# `EXPORT_FRAMERATE` -- earlier than it fell before. Chosen by simulating
# `export.select_frames` at candidate values and picking the one landing the
# camera switch exactly 450 frames earlier (verified, not estimated).
#
# Two side effects, both accepted: (1) this reclaimed stretch has sparser WA
# than NA coverage, so the render is ~360 frames (12s) shorter overall, not
# just re-labelled; (2) `SCALE_REGIME_B_START` is *derived* from this constant
# (turn 5's design -- one dial keeps the scale schedule continuous at wherever
# the switch actually is), so it moved with it automatically and needs no
# separate edit. The switch no longer coincides with the degraded-pointing
# window's edge (it used to, when this constant did nothing and the window
# alone set the boundary), so `register`'s `centering`-change break rule may no
# longer fire at the camera switch itself -- unverified until `register` is
# re-run over the new frame list.
CAMERA_SWITCH_START = datetime(1980, 10, 25, 21, 29, 22, tzinfo=UTC)
CAMERA_SWITCH_END = datetime(1980, 12, 1, 21, tzinfo=UTC)  # WA->NA; lands at video 04:07

# Filters excluded from every export recipe (turn 10). Wide-angle-only
# oddities: a designed methane/sodium photometry campaign plus CH4_JS riding
# inside routine colour sequences (turns/8/rare_filters.md). Narrow passbands
# and long exposures make brightness steps the normalizer cannot reconcile with
# their neighbours. Excluded here rather than in QC because which filters make a
# nice video is an export choice, not a data-quality one -- the rows stay
# is_used and every stage still computes them. Costs cadence, not continuity;
# re-including CH4_JS alone is a one-tuple edit. See KI-15.
EXPORT_EXCLUDED_FILTERS = ("SODIUM", "CH4_U", "CH4_JS")

# Scale continuity (turn 5). The two cameras' plate scales differ by
# R = s_WA / s_NA = 7.4956, so a hard camera switch pops Saturn's apparent size
# by that factor. The fix schedules the OUTPUT scale sigma (deg per canvas px)
# continuously across the encounter and derives each frame's zoom as
# z = plate_scale / sigma -- which makes a pop structurally impossible, since
# displayed diameter theta/sigma has no camera term. See turns/5/build.md §3.
#
# SCALE_Z_NA_CUT is the single dial: it sets sigma at both cutovers, and thereby
# the worst-case wide-angle blur (0.66 -> 20% of native) traded against how much
# the approach is compressed (0.66 -> 1.5x).
SCALE_Z_NA_CUT = 0.66
SCALE_REGIME_B_START = CAMERA_SWITCH_START  # cut 1: narrow -> wide
SCALE_REGIME_B_END = CLOSEST_APPROACH  # zoom reaches wide-angle native
SCALE_REGIME_C_START = CLOSEST_APPROACH
SCALE_REGIME_C_END = CAMERA_SWITCH_END  # cut 2: wide -> narrow
SCALE_RESAMPLE_FILTER = "LANCZOS"  # or "BICUBIC" if limb ringing is objectionable
SCALE_LANCZOS_SUPPORT = 3  # filter support, in source px; sets the crop margin

# Degraded-pointing windows (turn 6). The Voyager C-kernel has a three-day hole
# over 1980-10-29..31: 87% of narrow-angle and 97% of wide-angle frames there get
# pointing borrowed from an unrelated observation up to 12.8 minutes away, so the
# prediction is not degraded but *unrelated* (KI-7). Inside these windows we:
#
#   * take the wide-angle camera -- not because the error is smaller (canvas
#     error is e/sigma, identical for both), but because its field covers 253% of
#     the canvas against narrow angle's 34%, so Saturn stays whole instead of
#     being truncated by the frame edge; and
#   * place frames SOURCE-centred, trusting the mission's own aim. Measured over
#     all 122 wide-angle frames in the gap, Saturn sits a median 49 px from the
#     frame centre and is inside the visible window in 100% of them -- a better
#     estimator than the kernel.
#
# Swapping cameras mid-regime introduces no size pop, because displayed diameter
# is theta/sigma and sigma carries no camera term.
# See turns/6/options_for_fixing_missing_centering_data.md.
DEGRADED_POINTING_WINDOWS = (
    (datetime(1980, 10, 29, tzinfo=UTC), datetime(1980, 11, 1, tzinfo=UTC)),
)
DEGRADED_POINTING_CAMERA = INSTRUMENT_WA

# De-rotation (turn 7). Saturn's roll about the camera->Saturn axis sweeps 341
# deg across the encounter, with steps up to 15 deg between adjacent rendered
# frames -- visibly distracting. Unlike position, the roll is ACCURATE: it comes
# from the C-matrix's twist component, and predicted ring ellipses align with
# the real rings across the full range of orientations. So it needs no
# detection, only applying. Rotating each frame by
#   rotation_deg = tilt_target(t) - pole_pos_angle_deg
# holds the pole at a fixed angle per leg -- see the TILT_* values below.
# See turns/7/build.md and turns/8/build.md.
# Turn 8: hold a constant TILT rather than standing the pole upright. Turn 7
# targeted 90 deg (pole vertical), which removed the wobble but also removed a
# tilt worth keeping. The target is now a per-leg constant, taken from the
# opening frames of each leg where the pole angle is stable to <0.25 deg.
# These are aesthetic dials -- change them freely, then
#   inv mark-dirty saturn-centered-scaled && inv saturn-centered-scaled
TILT_INBOUND_TARGET_PA_DEG = 47.5  # pole angle held before closest approach
TILT_OUTBOUND_TARGET_PA_DEG = 248.5  # ... and after (Saturn is near-inverted)
TILT_SEGMENT_BOUNDARY = CLOSEST_APPROACH

# Rotation during untrusted pointing -- turn 7's original decision, replaced
# turn 23 (KI-36). `scale_schedule.rotation_for` still returns exactly 0.0
# whenever `centering != "saturn"` (a degraded-pointing window or a KI-16
# pixel-contradicted frame) -- turn 7's own reasoning was "if a record is
# untrusted enough to stop centring on it, it is untrusted enough not to
# rotate by it." True, but the visible result was a snap from the held target
# angle down to raw 0 deg and back -- reported (turn 22) as "tilted", and as a
# continuous "wobble" across the three-day degraded window.
#
# This flag makes the STAGE -- not `rotation_for`, which stays pure and is
# still tested at 0.0 -- carry the last trusted rotation forward instead of
# resetting it: the same "don't reset what was already trusted" pattern
# `register` already uses for `unmatched` frames. It changes only the tilt
# (rotation about the camera-Saturn axis); centring/position logic is
# completely unaffected.
#
# On (turn 23, `KI-36`), after a labeled-frame-range comparison render: fully
# fixes the short KI-16 `contradicted` clusters (no user-visible tilt left),
# but only partially fixes the three-day degraded window itself (1980-10-29..
# 31) -- the held level is now roughly right instead of snapping to 0, but a
# real residual wobble remains, because position is *also* badly wrong there
# (register applies 300-430 canvas px corrections with 0.97-0.99 agreement in
# that window) and the raw predicted twist itself is off by ~9 deg from the
# trusted boundary values, so there is no trustworthy rotation record to
# track, held or applied. See `KI-36` for the full writeup and why fixing the
# remainder is parked on turn 22's limb-fit rather than built standalone.
SCALE_ROTATION_CARRY_FORWARD = True

EXPORT_SOURCE_SIZE = 1000
EXPORT_CANVAS_SIZE = 2000
EXPORT_FRAMERATE = 10  # 30 until turn 42; Bryce chose 10 fps after the turn 41 trials
EXPORT_FFMPEG_ARGS = ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18"]
ANNOTATE_COLOR = (100, 180, 255)  # RGB
ANNOTATE_POS_XY = (10, 10)  # canvas pixels, top-left origin
ANNOTATE_FONT_NAME = "DejaVuSansMono.ttf"
ANNOTATE_FONT_SIZE = 14

# Triage annotation (`--triage` on `inv export`): a bigger, background-boxed
# overlay meant to be read while scrubbing a 2000px-canvas video, not just when
# paused -- ANNOTATE_FONT_SIZE=14 disappears at that scale. Frame number is the
# thing to jot down while watching; product_id and time are there so the frame
# resolves without a second lookup once you go inspect it (`frames.csv`, or the
# `notebook-centering` frame selector, ties back to the same product_id).
TRIAGE_ANNOTATE_FONT_SIZE = 40
TRIAGE_ANNOTATE_BG_COLOR = (0, 0, 0)
TRIAGE_ANNOTATE_BG_PADDING = 10
TRIAGE_FLAG_COLOR = (255, 80, 80)  # fallback / clipped -- known, self-explaining problems

# Frame-to-frame registration (item 4; KI-5) -- turn 18
#
# Each frame is aligned to the one before it, so consecutive frames match by
# construction; drift is bled off by pulling Saturn's brightness centre of
# gravity back toward the centre of frame. SPICE seeds the chain and no more.
#
# It cannot do more: measured over 120 consecutive narrow-angle pairs, SPICE's
# own frame-to-frame disagreement is median 9.6 px but p90 40.6 and max 80.9 --
# one pair in five off by over 20 px. KI-5's "~11 px" is the median only.
#
# Correlation happens at OUTPUT scale: one working pixel is a fixed number of
# canvas pixels, so the measurement is in the units that matter visually and the
# 7.5x camera change stops being a discontinuity.
#
# Turn 19 went to 1:1. At 4 canvas px the measurement quantum was larger than the
# residual being chased; measured on good pairs, 1:1 costs nothing in quality
# (agreement 0.778 at 4:1 against 0.770 at 1:1) and a great deal in time -- a
# sweep goes from ~10 min to ~90 min.
REGISTER_CANVAS_PER_WORK_PX = 1.0
# At 1:1 the array size IS the field of view. 1024 already contains a whole
# 1000 px source frame at zoom <= 1 (70% of rendered frames) and costs a quarter
# of the larger array: 0.28 s/frame against 1.31. Above zoom 1 the array covers
# the whole 2000 px canvas. Chosen per PAIR, from the larger of its two zooms,
# because both frames must share a shape for the FFT.
REGISTER_WORK_PX_LOW = 1024
REGISTER_WORK_PX_HIGH = 2048
REGISTER_MIN_VALID_FRACTION = 0.03  # below this the patch is mostly nothing
# The bounded search is gone (turn 19). It was measurably truncating real motion
# of 230-260 canvas px, but unbounded, the global maximum of the surface is often
# an artifact -- on 4 of 14 good pairs it scored 0.09, 0.00, 0.60 and 0.21 where
# the bounded answer scored 0.91, 0.58, 0.87 and 0.53. So the surface is searched
# whole, the strongest separated peaks are kept, and agreement picks between
# them. Measured: improves 4 of 14 good pairs, unchanged on 9, worse on 1, and
# rescues 7 of 10 pairs that previously matched nothing.
REGISTER_CANDIDATE_PEAKS = 12
# Separation only has to stop one peak being counted twice through its own
# shoulders, and a phase-correlation peak is 1-3 px wide. It must stay SMALL:
# the true shift is usually close to the spurious one it competes with -- turn
# 17's measured zero-lock had the true peak 41 px away -- so a wide separation
# blanks the answer along with the artifact. 48 did exactly that.
REGISTER_PEAK_SEPARATION_PX = 8
REGISTER_AGREEMENT_DOWNSAMPLE = 4  # candidates are scored downsampled; the winner is not
# Agreement is the correlation coefficient at the claimed shift. Peak strength is
# not usable (3.88 peak-to-next on a zero-lock that missed 137 px) and neither is
# bidirectional consistency, which is satisfied identically.
#
# This is no longer a gate that refuses a measurement -- agreement now *chooses*
# one. It is a last resort only: a pair where even the best candidate scores
# below this has no measurable relationship at any shift, and applying its answer
# would put a several-hundred-pixel lurch in the film. At 0.25 it fired on 7.5%
# of frames; near zero it fires on ~2%.
REGISTER_MIN_AGREEMENT = 0.10
# Missing-data regions are rejected in *normalised* units, so a frame-wide DC
# pedestal cannot disqualify a whole frame. A dropout sits far below the local
# sky however the frame is scaled.
REGISTER_DROPOUT_SIGMA = 8.0
# Drift control. Half-life in seconds of finished video, so it is a statement
# about what the eye sees rather than about frame counts.
REGISTER_DRAG_HALFLIFE_S = 1.0

# Hard ceiling on the chain's cumulative offset from SPICE, in canvas px
# (turn 21, KI-32/KI-35). A legitimate correction should never approach this --
# SPICE's own error is tens of px (KI-5), the largest confirmed-real per-step
# motion measured is 230-260px (turn 19) -- so anything reaching it is a
# correlator/anchor failure, not a real correction. Radial clamp (on
# magnitude, not per-axis), applied after the chain step and the drag both
# run, so it also backstops a bad CoG jump, not just a bad correlation. Safety
# net only: it does not fix a loss of lock, only bounds how far off-canvas one
# can push Saturn.
REGISTER_MAX_OFFSET_PX = 1000.0

# CoG-proximity prior for candidate selection (turn 21, KI-35): a soft nudge
# toward whichever peak lands closer to the CoG-based drag target, added to
# (not replacing) the real-pixel agreement score used to RANK candidates only
# -- the *reported* agreement (the KI-32/`REGISTER_MIN_AGREEMENT` column) stays
# the pure, unbiased real-pixel correlation, never mixed with this term.
#
#   candidate_score = agreement + REGISTER_ANCHOR_PRIOR_WEIGHT
#                                  * exp(-(distance_to_anchor / REGISTER_ANCHOR_PRIOR_SIGMA) ** 2)
#
# SIGMA solves exp(-(1000/sigma)**2) = 0.1 exactly: gentle at ordinary
# distances (0.977x bonus retained at 100px away) and fades hard past a few
# hundred px (0.10x at 1,000px, ~0x at the canvas span) -- discourages a candidate
# that flings Saturn far from its own brightness without disqualifying anything
# outright, the same "soft, not hard" lesson turn 19 learned about a bounded
# search. WEIGHT is 0.25x the correlation coefficient's true range ([-1, 1] ->
# range 2). Both are a first, deliberately mild try specified by the user, not
# re-derived from a validation set -- see KI-35. weight=0.0 recovers
# pre-turn-21 behaviour exactly.
REGISTER_ANCHOR_PRIOR_SIGMA = 1000.0 / math.sqrt(math.log(10))  # ~= 659.01
REGISTER_ANCHOR_PRIOR_WEIGHT = 0.5

# Spectral whitening exponent for `register.correlation_surface` (KI-34).
# R_gamma = R * |R|^(gamma - 1): 0.0 is full whitening -- classic phase
# correlation / PHAT, every frequency counted equally regardless of how much
# real signal it carried -- and 1.0 is ordinary, unwhitened cross-correlation.
#
# 0.25 adopted as the default in turn 21, on a full-archive register
# comparison (not just the one pair that found the idea) plus a full rendered
# video, both reviewed by the user: it recovers the motivating pair (0.00 ->
# 0.92 agreement) and the archive-wide median/agreement are essentially
# unchanged. It is NOT a strict improvement -- the tail is worse, not better:
# unmatched frames rose 59 -> 144 (0.6% -> 1.6%) and the worst applied offset
# rose from 2,023 to 2,941 canvas px. In particular it makes the "closing WA"
# segment's already-known tail problem (KI-32) measurably worse, confirmed by
# name in turn 21's frames-05143-05419 investigation. Accepted anyway as
# a net improvement for now; KI-34 carries the full trade-off writeup. Still
# not wired to any CLI flag or stage parameter -- changing it at all means
# editing this constant or setting it at runtime before calling the stage
# directly.
REGISTER_WHITENING_GAMMA = 0.25
# The blind-frame counter, the reseed and the cadence-gap rule are gone (turn
# 19). A frame is never refused a measurement for being far from its predecessor
# in time; if the two frames match, the gap did not matter, and if they do not,
# agreement says so without a clock being consulted.
#
# The chain breaks in exactly two places, neither of them about the camera:
# the dwell window, where the video is cut anyway, and a change of `centering`,
# where the schedule switches between placing a frame on SPICE's prediction and
# placing it on the frame centre. Frames either side of that are positioned by
# different rules, so their content does not correspond by construction. Ten
# such pairs measured in turn 19, one of which was the October camera cut --
# true when CAMERA_SWITCH_START did nothing and the degraded-pointing window
# alone set that boundary. Moving CAMERA_SWITCH_START earlier (see its own
# comment) separated the two, so this count is unverified until `register` is
# re-run over the new frame list.

# --------------------------------------------------------------------------
# Jump-correction annotation tool (turn 31) -- `inv annotate-jumps`
# --------------------------------------------------------------------------

# Auto-register's search window, canvas px: a human has already placed the
# frame roughly right by eye, so this is sub-pixel refinement, not a second
# opinion about where Saturn is -- deliberately small (turns/31/brief.md §F).
REGISTER_ANNOTATE_SEARCH_RADIUS_PX = 8.0

# Default working-group bounds on first load, matching turn 30's worst_10pct.
REGISTER_ANNOTATE_DEFAULT_LOWER_PCT = 0.0
REGISTER_ANNOTATE_DEFAULT_UPPER_PCT = 10.0

REGISTER_ANNOTATE_PORT = 5057

# The grey dwell still tuning tool (`inv tune-dwell`, turn 46).
TUNE_DWELL_PORT = 5058
# The archive writes this where the vidicon saturated. Such pixels are not scene
# brightness, so the tuning histograms and the histogram-blend curve leave them out.
TONE_SATURATED_DN = 32767.0

# --------------------------------------------------------------------------
# ORB alignment (turn 40): orb_features -> orb_blemishes -> orb_matches ->
# rotation_fix -> orb_links -> orb_solve. Every value is the one the turn 37-39
# trials were judged on (`src/orb_trial/`, `src/frame_checks/`, KI-63).
# --------------------------------------------------------------------------

# The view keypoints are found on: the source resampled by the frame's zoom,
# unrotated, reaching this far from the base centre in canvas px.
ORB_VIEW_REACH_PX = 1100
# Square-root stretch between these percentiles of the frame's own scene pixels.
ORB_STRETCH_PERCENTILES = (1.0, 99.8)
# Keypoints are not taken within this many source px of padding or a dropout.
ORB_EDGE_ERODE_SOURCE_PX = 15
# Blur before the stretch. Without it, sky noise takes every keypoint on the
# colour-filter frames around 5250-5725 (KI-63).
ORB_BLUR_SIGMA_SOURCE_PX = 1.0
# A run of sub-floor pixels at least this long along a row is a dropout; shorter
# runs are sky noise dipping below the floor.
ORB_DROPOUT_MIN_RUN_PX = 9
ORB_MAX_FEATURES = 4000
# OpenCV's default of 20 finds a median of 18 keypoints a frame here (turn 37).
ORB_FAST_THRESHOLD = 3
ORB_WORKERS = 2

# Blemishes: source bins where keypoints recur in far more frames than the bins
# around them belong to the camera, not the sky.
ORB_BLEMISH_BIN_PX = 4
ORB_BLEMISH_MIN_FRAME_FRACTION = 0.01
ORB_BLEMISH_NEIGHBOURHOOD_BINS = 15
ORB_BLEMISH_OVER_NEIGHBOURHOOD = 3.0

# Each frame is matched against the frames this many later in the film. The
# position solve uses only ALIGN_LINK_OFFSETS of them; the rest feed the
# rotation measurement.
ORB_MATCH_OFFSETS = (1, 2, 3, 4, 5, 6, 7, 8, 10, 13, 16)
ORB_RATIO = 0.8  # Lowe's ratio test
ORB_MAX_MATCHES = 800  # the closest matches by descriptor distance are kept
# The rotation + scale + shift fit per pair, which assumes no rotation.
ORB_FIT_RANSAC_TOL_PX = 6.0
ORB_FIT_RANSAC_ROUNDS = 2000
ORB_FIT_SEED = 39

# Rotation fix. A fit is believed with enough inliers spread wide enough, and a
# scale near 1 (zoom comes from a trustworthy schedule).
ROTFIX_MIN_INLIERS = 15
ROTFIX_MIN_SPREAD_PX = 60.0
ROTFIX_MAX_SCALE_ERROR = 0.03
ROTFIX_FIT_WEIGHT_SATURATES_AT = 50
# Two pulls toward the schedule: a strong one to detect episodes (a weak one lets
# small biases add up into false slow drifts), a weak one to measure their size
# (a strong one shrinks real errors).
ROTFIX_DETECT_PRIOR_WEIGHT = 0.1
ROTFIX_PRIOR_WEIGHT = 1.0e-3
ROTFIX_ROBUST_SCHEDULE_DEG = (8.0, 4.0, 2.0, 1.0, 0.5)
ROTFIX_ROUNDS_PER_C = 3
ROTFIX_FLAG_DEG = 0.75  # a smoothed error at least this big counts as affected
ROTFIX_MIN_LINKS = 3  # believed fits a frame needs to be measured at all
ROTFIX_EPISODE_MIN_FRAMES = 5
ROTFIX_EPISODE_MERGE_GAP = 15
ROTFIX_SMOOTH_FRAMES = 5  # median window, within one filter
# The ring-axis gate (decided 2026-11-08): an episode is applied only if the
# correction cuts the scatter of Saturn's and the rings' long axis, measured from
# pixels alone, by at least this fraction. A judgement.
ROTFIX_AXIS_MIN_CUT = 0.25
ROTFIX_AXIS_MIN_ELONGATION = 1.5
ROTFIX_AXIS_PANE_PX = 500
# Below this many usable frames the axis cannot judge an episode, which is then
# not applied.
ROTFIX_AXIS_MIN_FRAMES = 5

# A pin's rotation counts as set by hand when it is at least this far from 0;
# such a pin's rotation replaces the measured correction (placement.compose).
PIN_ROTATION_TOL_DEG = 0.01

# Links: one shift per pair from its stored matches, under the corrected rotation.
ALIGN_LINK_OFFSETS = (1, 2, 3, 5, 8)
ALIGN_VOTE_TOL_PX = 3.0
ALIGN_VOTE_TOL_PER_ZOOM = 1.5  # a source pixel is `zoom` canvas px

# The position solve: least squares over every film frame.
ALIGN_MIN_INLIERS = 8
ALIGN_MIN_INLIER_RATIO_OVER_RUNNER_UP = 1.5
ALIGN_INLIER_WEIGHT_SATURATES_AT = 50
ALIGN_PIN_WEIGHT = 1.0e4
ALIGN_COG_LAMBDA = 1.0e-3  # the weak pull toward the centre of brightness
ALIGN_RIDGE = 1.0e-8  # keeps a frame with no links and no CoG at its base position
ALIGN_ROBUST_C_SCHEDULE_PX = (200.0, 100.0, 50.0, 25.0, 12.0, 6.0)  # Cauchy scale, tightening
ALIGN_ROBUST_ROUNDS_PER_C = 3
ALIGN_GOOD_LINK_WEIGHT = 0.5  # a link whose final robust weight is above this is good

# The pinning review list (`orb_solve`'s review columns, `inv orb-review`).
ALIGN_REVIEW_FEW_LINKS = 2  # 1..this many good links: "few links"
ALIGN_REVIEW_PIN_CONFLICT_PX = 25.0  # a pin's links off by this much: "pin conflict"
# A pin is stale when the frame before it, which it was lined up against in the
# annotation tool, has since moved by more than this many canvas px anywhere
# within half a canvas of the centre (`annotate.stale_pins`).
ANNOTATE_STALE_PIN_PX = 2.0

# --------------------------------------------------------------------------
# Filter comparison (turn 24) -- diagnostic only, no pipeline stage, no table
# --------------------------------------------------------------------------

# The six filters export actually renders (SODIUM/CH4_U/CH4_JS excluded, same
# set as EXPORT_EXCLUDED_FILTERS' complement) -- brief.md Q5.
FILTER_COMPARE_FILTERS = ("BLUE", "VIOLET", "GREEN", "CLEAR", "ORANGE", "UV")

# Spacing between grid instants across the whole mission. A coarse spread
# (brief.md Q2), not the timelapse's own cadence -- this is for eyeballing
# per-filter brightness behaviour across the mission, not for watching motion.
# ~114-day span / 8h -> ~340 grid frames -> ~170s of video at
# FILTER_COMPARE_FRAMERATE below. Tune from either end (coarser for a quick
# look, finer to study one regime) via `inv filter-compare --step-hours`.
FILTER_COMPARE_STEP_HOURS = 8.0

# Per-pane render size, px. 3 panes wide x FILTER_COMPARE_PANE_PX gives a
# 1920px-wide frame at the default.
FILTER_COMPARE_PANE_PX = 640

# Slideshow rate, not EXPORT_FRAMERATE's 30 -- each frame is a distinct
# instant hours apart, not a motion sequence, and needs to be readable.
FILTER_COMPARE_FRAMERATE = 2


# --------------------------------------------------------------------------
# Colour film (turn 42) -- the `repair_mask` stage and `inv export-colour`
# --------------------------------------------------------------------------

# Where the archive painted over each camera's reseau marks and fixed blemishes
# (KI-18), in GEOMED px. Found by comparing RAW with CLEANED in two products per
# camera: a repair seen in both is the camera's, a one-off is not. The marks'
# nominal positions are the same in every frame of a camera.
REPAIR_MASK_DIR = REPO_ROOT / "data/cache/repair_masks"
REPAIR_MASK_PRODUCTS = {
    INSTRUMENT_WA: ("C3465900_GEOMED", "C3478653_GEOMED"),
    INSTRUMENT_NA: ("C3432745_GEOMED", "C3561825_GEOMED"),
}
REPAIR_RESEAU_RADIUS_PX = 7  # GEOMED px; the painted patch is ~11 px across
REPAIR_BLEMISH_RADIUS_PX = 6
REPAIR_BLEMISH_MIN_AREA_RAW_PX = 9  # smaller changed components are not blemish repairs
REPAIR_BLEMISH_MIN_MARK_DIST_RAW_PX = 8  # nearer a mark, a change is the mark's repair
REPAIR_BLEMISH_MATCH_RAW_PX = 3  # the same blemish in both products, within this

# The colour film's canvas, px. Placement is the film's own, scaled to this size;
# every pixel-sized constant in `colour` scales with it (1000 is the reference).
COLOUR_CANVAS_PX = 1000
# Tone: black is each channel's own median sky; white is shared, at this
# percentile of the brightest channel; one gamma for all three keeps the hue.
COLOUR_WHITE_PERCENTILE = 99.7
COLOUR_GAMMA = 0.6
# Each pixel's colour pushed this many times further from its own grey level
# (1.0 = natural, 2.5 = turn 42's "enhanced"; turn 43 settled halfway).
COLOUR_SATURATION = 1.75
# The burned-in caption's colour: cornflower blue.
COLOUR_CAPTION_RGB = (100, 149, 237)

# Grouping: every GREEN frame anchors a group (ORANGE where no GREEN is within
# COLOUR_MAX_DT_S), and takes the nearest ORANGE/GREEN/BLUE/VIOLET of the same
# camera within it. One approach B-O-G-U-V cycle is ~28 min.
COLOUR_MAX_DT_S = 20 * 60
# Fallback channels, linear in wavelength (ORANGE 591, GREEN 566, BLUE 480 nm):
# R = G + 0.29 (G - B); G = 0.775 O + 0.225 B. BLUE = 1.45 x VIOLET, Saturn's
# BLUE/VIOLET ratio, measured at 1.35-1.6 across the film.
COLOUR_R_FROM_G_MINUS_B = 0.29
COLOUR_G_FROM_O_AND_B = (0.775, 0.225)
COLOUR_B_PER_V = 1.45
# A frame whose sky is not flat (a background step or a band of bad lines, KI-25)
# is swapped for the next-nearest of its filter: flagged at this many times the
# group's median sky spread, and at least COLOUR_SKY_SPREAD_MIN.
COLOUR_SKY_SPREAD_FACTOR = 3.0
COLOUR_SKY_SPREAD_MIN = 0.05
# Skip a group (or CLEAR frame) whose frames share less than this of the canvas.
COLOUR_MIN_OVERLAP = 0.02
# Each channel is shifted onto the reference by phase correlation, unless the
# shift is bigger than this (canvas px at 1000) or the peak weaker than this.
COLOUR_MAX_SHIFT_PX = 25.0
COLOUR_MIN_SHIFT_RESPONSE = 0.05
# Partial-readout edit modes transmit only the middle of each line; the rest is
# fill that calibrates to ~-200 DN, not zero (KI-27). GEOMED columns that hold
# real data (measured: 3:5 -> 215..780, 1:2 -> 262..732), trimmed by a few px.
COLOUR_TRANSMITTED_COLS = {"3:5": (220, 776), "1:2": (266, 728)}

# CLEAR fill: grey CLEAR frames in the gaps in the colour film. A gap is two
# consecutive colour frames further apart than GAP_FACTOR x the usual spacing
# there (the median of NEIGHBOURS gaps) and more than MIN_GAP_MIN; its CLEAR
# frames are thinned to that usual spacing. Long exposures (meant for the night
# side) blow the rings out. The vidicon clips the lit crescent in most CLEAR
# frames; the range from KNEE x clip up to clip is lifted smoothly so the plateau
# lands at TOP (0.8 = 204/255, turn 43: a light grey, not white) rather than
# full white.
CLEAR_FILL_GAP_FACTOR = 2.5
CLEAR_FILL_MIN_GAP_MIN = 60
CLEAR_FILL_NEIGHBOURS = 21
CLEAR_FILL_MAX_EXPOSURE_S = 10.0
CLEAR_FILL_MAX_SKY_SPREAD = 0.1  # good frames < 0.02, dropout bands 0.2-4
CLEAR_FILL_TOP = 0.8  # was 0.9 through turn 42; turn 43 wanted it ~10% lower
CLEAR_FILL_KNEE = 0.35  # was 0.5 through turn 42; lower lifts the rings more

# Turn 43: the late-departure leg recedes slowly and was judged boring at full
# cadence (video ~2:40-3:40 in the turn-42 render). Every other colour/CLEAR
# frame whose own time falls in [START, END) is dropped from the sequence pass
# -- real frames removed, not sped-up playback. Bounds are this stretch's own
# first and last frame times in that render, so the window means the same
# thing regardless of any other turn-43 change to pacing or frame count.
COLOUR_DECIMATE_START = datetime(1980, 11, 26, 16, 35, 47, tzinfo=UTC)
COLOUR_DECIMATE_END = datetime(1980, 12, 15, 13, 26, 59, tzinfo=UTC)
