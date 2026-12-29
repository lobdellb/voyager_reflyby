"""Horizontal dropout bands: detection and a review render.

A dropout band is a run of image lines that never arrived. The Voyager EDR
line prefix records them explicitly -- the samples-per-line field reads 0
where the band sits and 800 everywhere else -- and MIPL wrote the missing
lines as DN 0. The archive's own repair pass (`VGRFILLIN`) is documented as
having "generally no effect on Saturn images", so the zeros survive to the
`_CLEANED` product untouched. Calibration then subtracts a dark-current frame
from those zeros, which is what turns a run of missing lines into the dark bar
we actually see: a constant negative pedestal of 50-250 DN carrying the dark
frame's noise and none of the scene's.

Two consequences follow, and only the second one is cosmetic:

1. The band is roughly 10% of the frame and is the darkest thing in it, so the
   export's p1/p99 stretch puts its low threshold *inside the band*. The sky
   then renders at 53-106/255 instead of 4-14/255. The bar does not merely look
   bad; it relevels every other pixel in the frame.
2. The band itself reads as a black bar, and obscures Saturn when it crosses.

Detection works on the row-median profile rather than the row *mean*: Saturn's
limb moves the mean of the rows it crosses, but a dropped line moves the whole
width at once, so the median separates the two without a limb-shaped false
positive. See `triage.frame_stats.band` for the earlier, weaker version of this
measurement -- that one asks whether any step crosses the full width, this one
asks which specific rows are sitting on a pedestal.

**The threshold is absolute, against zero, not relative to the frame's own
median.** Calibration subtracts the dark current, so a healthy frame's sky sits
within a few DN of zero and real scene content is brighter; a dropout is the
only thing in the frame that can sit far *below* zero, because it is a dark
frame subtracted from no signal at all. The relative version of this test is
wrong in an instructive way: on any frame where Saturn covers more than half
the width -- which is most of closest approach -- the median row level *is the
planet*, so the empty sky beside it reads as a 400-row band several hundred DN
"below sky" and the frame is flagged for the one part of it that is healthy.
That inversion put 2,100 false positives into the first review render.

Nothing here writes to the database or to the curated lists. It measures, and
it renders for a person to check.
"""

from __future__ import annotations

import pickle
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from voyager_flyby import config, triage

# A band has to be this tall and this far below zero to be called a dropout.
# The height floor is what keeps reseau-removal residue and single mis-levelled
# lines out; 20 GEOMED rows is 16 raw lines, which is the smallest loss the
# telemetry can produce (see MIN_BLOCK_LINES). The depth floor sits well under
# the shallowest measured dropout (p90 of the observed distribution is -58 DN)
# and well over the few-DN scatter of a calibrated sky.
MIN_HEIGHT = 20
MIN_DEPTH = 40.0

# Where a calibrated sky sits. Not fitted per frame -- see the module docstring
# for why estimating it from the frame is what broke the first version.
SKY_DN = 0.0

# A "band" taller than this fraction of the footprint is not a band: it is a
# frame-wide negative pedestal, which `triage.classify` already calls dc_offset.
# Reporting it here would relabel a whole-frame fault as a dropout.
MAX_FOOTPRINT_FRACTION = 0.85

# Deliberately below the thresholds above, to render the near-misses for review
# alongside the detections. A classifier is only checkable if the frames it
# *nearly* caught are in front of you too.
LOOSE_HEIGHT = 6
LOOSE_DEPTH = 12.0

# Losses are quantized: measured across sampled `_RAW` products, every dropout
# run is a whole multiple of 16 image lines and starts on a 16-line boundary in
# the line-group counter carried in the line prefix. In GEOMED coordinates that
# is 20 rows, since GEOMA resamples 800 lines onto 1000.
MIN_BLOCK_LINES = 16
GEOMED_ROWS_PER_RAW_LINE = 1000 / 800

REVIEW_PX = 600


@dataclass(frozen=True)
class Band:
    """One run of dropped lines, in GEOMED row coordinates."""

    start: int  # first affected row, inclusive
    end: int  # last affected row, inclusive
    level: float  # median DN inside the band; negative, since sky is ~0

    @property
    def depth(self) -> float:
        """How far below a calibrated sky the band sits. Negative by construction."""
        return self.level - SKY_DN

    @property
    def height(self) -> int:
        return self.end - self.start + 1

    @property
    def raw_lines(self) -> float:
        """Height expressed in raw 800-line image lines, for the 16-line check."""
        return self.height / GEOMED_ROWS_PER_RAW_LINE


def _central(a: np.ndarray) -> np.ndarray:
    """The middle half of the columns.

    GEOMA resamples the 800x800 frame onto a 1000x1000 grid and pads what falls
    outside with exact zeros, so the frame's footprint is a barrel shape whose
    corners are padding. The bulge is at the middle columns, so measuring there
    keeps the curved corners out of every row statistic.
    """
    n = a.shape[1]
    return a[:, n // 4 : 3 * n // 4]


def footprint_rows(a: np.ndarray) -> tuple[int, int] | None:
    """First and last row carrying resampled data, or None if the frame is empty.

    Padding is exactly zero and a dropout band is *not* -- it holds the negative
    pedestal -- so testing for exact zeros separates the two. This matters: a
    dropout in the first data lines would otherwise merge with the padding above
    it and be dismissed as a frame edge.
    """
    filled = (_central(a) != 0).mean(axis=1) > 0.5
    idx = np.flatnonzero(filled)
    if idx.size == 0:
        return None
    return int(idx[0]), int(idx[-1])


def row_levels(a: np.ndarray) -> np.ndarray:
    """Per-row median over the central columns: the level each line sits at."""
    return np.median(_central(a), axis=1)


def _runs(mask: np.ndarray) -> Iterator[tuple[int, int]]:
    """Yield (start, end) inclusive index pairs for each contiguous True run."""
    idx = np.flatnonzero(mask)
    if idx.size == 0:
        return
    breaks = np.flatnonzero(np.diff(idx) != 1)
    starts = np.concatenate(([idx[0]], idx[breaks + 1]))
    ends = np.concatenate((idx[breaks], [idx[-1]]))
    for s, e in zip(starts, ends, strict=True):
        yield int(s), int(e)


def bands_from_levels(
    levels: np.ndarray,
    top: int,
    *,
    min_height: int = MIN_HEIGHT,
    min_depth: float = MIN_DEPTH,
) -> list[Band]:
    """Runs of rows sitting below a calibrated sky, given the footprint profile.

    Split out from `find_dropout_bands` so a caller scanning the whole cache can
    compute the row profile once -- the pickle load and the median are the
    expensive part -- and then apply several threshold pairs to it for free.

    The threshold is the larger of `min_depth` and six times the profile's own
    step scale, so a noisy frame does not fire on its noise and a quiet one
    still needs an absolute drop before anything is called a dropout.
    """
    if levels.size < min_height:
        return []
    step = float(np.median(np.abs(np.diff(levels)))) * 1.4826
    threshold = SKY_DN - max(6.0 * step, min_depth)
    ceiling = MAX_FOOTPRINT_FRACTION * levels.size
    bands = []
    for s, e in _runs(levels < threshold):
        height = e - s + 1
        if min_height <= height <= ceiling:
            bands.append(Band(top + s, top + e, float(np.median(levels[s : e + 1]))))
    return bands


def find_dropout_bands(
    a: np.ndarray,
    *,
    min_height: int = MIN_HEIGHT,
    min_depth: float = MIN_DEPTH,
) -> list[Band]:
    """Runs of rows sitting on a negative pedestal, inside the frame footprint."""
    fp = footprint_rows(a)
    if fp is None:
        return []
    top, bottom = fp
    return bands_from_levels(
        row_levels(a)[top : bottom + 1], top, min_height=min_height, min_depth=min_depth
    )


def load_image(product_id: str, images_dir: Path | None = None) -> np.ndarray:
    d = Path(images_dir) if images_dir else config.IMAGES_DIR
    return pickle.loads((d / f"{product_id}.pkl").read_bytes()).astype(np.float32)


# --------------------------------------------------------------------------
# review rendering
# --------------------------------------------------------------------------


def _band_caption(bands: list[Band]) -> str:
    if not bands:
        return "no band detected"
    return "  ".join(
        f"rows {b.start}-{b.end} (h={b.height}, {b.raw_lines:.0f} raw lines, {b.depth:.0f} DN)"
        for b in bands
    )


def render_review(
    product_id: str,
    a: np.ndarray,
    bands: list[Band],
    loose: list[Band],
    meta: dict | None = None,
) -> Image.Image:
    """One panel per frame: the export's own stretch, plus what was measured.

    The pipeline stretch is used deliberately -- this is the picture the film
    would show, so a band that is invisible here is a band that does not matter
    to the film, whatever the numbers say.
    """
    head = 40
    img = Image.new("RGB", (REVIEW_PX, REVIEW_PX + head), "#181818")
    thumb = Image.fromarray(triage.stretch_pipeline(a), "L")
    scale = REVIEW_PX / a.shape[0]
    img.paste(thumb.resize((REVIEW_PX, REVIEW_PX), Image.LANCZOS).convert("RGB"), (0, head))

    d = ImageDraw.Draw(img)
    meta = meta or {}
    d.text((6, 4), product_id, fill="#ffe")
    d.text(
        (6, 16),
        f"{str(meta.get('image_time', ''))[:19]}  {meta.get('filter_name', '')}  "
        f"exp={meta.get('exposure_duration', '')}s",
        fill="#9cf",
    )
    shown = bands or loose
    d.text((6, 28), _band_caption(shown), fill="#fc6" if bands else "#888")
    # Mark what was measured, so a wrong call is legible as a wrong call rather
    # than as a frame that merely looks odd.
    for b in shown:
        y0, y1 = head + b.start * scale, head + (b.end + 1) * scale
        colour = "#f44" if bands else "#666"
        d.rectangle([0, y0, REVIEW_PX - 1, y1], outline=colour, width=2)
    return img


def review(
    product_ids: Iterable[str],
    out_dir: Path,
    meta: dict[str, dict] | None = None,
    images_dir: Path | None = None,
    no_band_limit: int | None = None,
    seed: int = 0,
    progress: int | None = 1000,
) -> dict[str, int]:
    """Classify each product and render it into has_band/ or no_band/.

    `no_band_limit` caps the negative class, which is otherwise most of the
    dataset. The cap keeps every near-miss -- a frame with a band under the
    thresholds -- and fills the remainder with a random sample of the clean
    ones, because a review of the negative class is only worth doing on the
    frames the detector nearly called.

    `progress` prints a line every N frames during the classify pass. Nothing is
    written to disk until that pass finishes, so without it a 20-minute run is
    indistinguishable from a hung one.
    """
    out_dir = Path(out_dir)
    has_dir, no_dir = out_dir / "has_band", out_dir / "no_band"
    for d in (has_dir, no_dir):
        d.mkdir(parents=True, exist_ok=True)

    ids = list(product_ids)
    strict: dict[str, list[Band]] = {}
    loose: dict[str, list[Band]] = {}
    for i, pid in enumerate(ids):
        # One pickle load and one row-median per frame; both threshold pairs are
        # then applied to the same profile, which is what makes the near-miss
        # class free rather than a second full pass over the cache.
        a = load_image(pid, images_dir)
        fp = footprint_rows(a)
        levels = row_levels(a)[fp[0] : fp[1] + 1] if fp else np.zeros(0, np.float32)
        top = fp[0] if fp else 0
        strict[pid] = bands_from_levels(levels, top)
        loose[pid] = (
            []
            if strict[pid]
            else bands_from_levels(levels, top, min_height=LOOSE_HEIGHT, min_depth=LOOSE_DEPTH)
        )
        if progress and (i + 1) % progress == 0:
            n_pos = sum(1 for v in strict.values() if v)
            print(
                f"  [band-review] classified {i + 1}/{len(ids)}  ({n_pos} with a band)", flush=True
            )

    positives = [p for p in ids if strict[p]]
    negatives = [p for p in ids if not strict[p]]
    if no_band_limit is not None and len(negatives) > no_band_limit:
        near = [p for p in negatives if loose[p]]
        clean = [p for p in negatives if not loose[p]]
        near = near[:no_band_limit]
        room = no_band_limit - len(near)
        rng = np.random.default_rng(seed)
        picked = rng.choice(clean, size=min(room, len(clean)), replace=False) if room > 0 else []
        negatives = sorted(near) + sorted(map(str, picked))

    counts = {"has_band": 0, "no_band": 0, "near_miss": 0}
    for group, pids, d in (("has_band", positives, has_dir), ("no_band", negatives, no_dir)):
        for pid in pids:
            a = load_image(pid, images_dir)
            sheet = render_review(pid, a, strict[pid], loose[pid], (meta or {}).get(pid))
            if group == "has_band":
                b = max(strict[pid], key=lambda x: x.height)
                name = f"h{b.height:04d}_d{abs(b.depth):04.0f}_{pid}.png"
            elif loose[pid]:
                b = max(loose[pid], key=lambda x: x.height)
                name = f"nearmiss_h{b.height:04d}_d{abs(b.depth):04.0f}_{pid}.png"
                counts["near_miss"] += 1
            else:
                name = f"clean_{pid}.png"
            sheet.save(d / name)
            counts[group] += 1
    counts["scanned"] = len(ids)
    return counts
