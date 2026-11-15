"""Untracked export: PNG frames + ffmpeg video.

Not tracked in the DB; overwrite-safe because every run writes to a fresh
output/export_{name}_{yyyyMMdd_hhmmss}/ directory. `resume` re-enters an existing
one and renders only the missing frames -- a restart rather than a checkpoint,
since the frame list is recomputed and the manifest rewritten in full.

Recipes differ in **one thing only** -- where the source frame is pasted on the
canvas. Selection, ordering, the camera-by-date filter, brightness rescaling,
annotation and encoding are all shared, which is what makes comparing two
recipes meaningful:

  basic            source-centered; every frame lands at the same coordinates.
  saturn_centered  pasted so the SPICE-predicted Saturn centre lands at the
                   canvas centre. Where that pushes the source off-canvas the
                   overlap is pasted and the rest clipped -- see paste_on_canvas.

`--compare` renders both over one identical frame list, loading each source
pickle once. `--limit` truncates the list for a quick look. Neither reshapes a
pipeline, so both are consistent with the "named recipes only" rule: adding a
new export *shape* still means adding a named recipe.

All filter_name values pass through untouched -- expect visible brightness
flicker, addressed in a later turn.
"""

import csv
import math
import pickle
import sqlite3
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from voyager_flyby import config, dwell, scale_schedule, triage
from voyager_flyby.placement import (
    FrameSequence,
    Transform,
    compose,
    pin_from_delta,
    pin_from_row,
)
from voyager_flyby.placement import select_camera as select_camera  # re-exported (turn 35)
from voyager_flyby.stages.ingest import pickle_path

FONT_DIRS = [
    Path("/usr/share/fonts/truetype/dejavu"),
    Path("/usr/share/fonts/TTF"),
    Path("/usr/local/share/fonts"),
]

PROGRESS_EVERY = 200


def _load_font(size: int = config.ANNOTATE_FONT_SIZE) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(config.ANNOTATE_FONT_NAME, size)
    except OSError:
        for d in FONT_DIRS:
            path = d / config.ANNOTATE_FONT_NAME
            if path.exists():
                return ImageFont.truetype(str(path), size)
    raise RuntimeError(
        f"font {config.ANNOTATE_FONT_NAME!r} not found (looked in PIL's search path and "
        f"{[str(d) for d in FONT_DIRS]})"
    )


# --------------------------------------------------------------------------
# placement
# --------------------------------------------------------------------------


def rescale(image: np.ndarray, p01: float, p99: float) -> np.ndarray:
    """Percentile-rescale the source to uint8. Degenerate thresholds -> black."""
    if p99 > p01:
        v = np.clip((image - p01) / (p99 - p01), 0.0, 1.0) * 255
    else:
        v = np.zeros_like(image)
    return v.astype(np.uint8)


def paste_on_canvas(
    v: np.ndarray, offset: tuple[int, int], fill: float = 0.0, canvas_size: int | None = None
) -> np.ndarray:
    """Paste the source onto a `fill`-coloured canvas at `offset` = (row, col), clipping.

    The offset is the canvas coordinate the source's (0, 0) lands on, and may be
    negative or beyond the canvas: `saturn_centered` legitimately produces large
    shifts near closest approach, where Saturn's centre can fall thousands of
    pixels outside the source frame. Whatever overlaps is pasted; the rest is
    clipped. A source entirely off-canvas yields a blank frame rather than an
    error -- deliberate, so frame numbering stays gapless for ffmpeg.

    `fill` is what the uncovered canvas holds. It defaults to 0, which is black
    for an already-rescaled uint8 frame. **For a float32 frame that has not been
    rescaled yet, 0 is not black** -- it is whatever `(0 - p01) / (p99 - p01)`
    turns out to be, and p01 is negative on 89% of this dataset, so the margins
    come out grey and flicker frame to frame. Callers on that path must pass
    `fill=p01` so the uncovered area rescales to exactly 0. See KI-22.
    """
    canvas_size = canvas_size if canvas_size is not None else config.EXPORT_CANVAS_SIZE
    # Preserve the input dtype: this is called both with rescaled uint8 frames
    # and with raw float32 ones (which must NOT be truncated before the
    # percentile rescale -- raw DN values run into the thousands).
    canvas = np.full((canvas_size, canvas_size), fill, dtype=v.dtype)
    src_h, src_w = v.shape
    r0, c0 = offset
    sr0, sc0 = max(0, -r0), max(0, -c0)  # first source row/col landing on canvas
    dr0, dc0 = max(0, r0), max(0, c0)  # where it lands
    h = min(src_h - sr0, canvas_size - dr0)
    w = min(src_w - sc0, canvas_size - dc0)
    if h > 0 and w > 0:
        canvas[dr0 : dr0 + h, dc0 : dc0 + w] = v[sr0 : sr0 + h, sc0 : sc0 + w]
    return canvas


def _crop_and_scale(
    image: np.ndarray,
    zoom: float,
    center_row: float,
    center_col: float,
    reach: float,
    filter_name: str | None = None,
) -> tuple[np.ndarray, int, int]:
    """Resample the source window within `reach` pixels of the centre point.

    Returns `(scaled, r_lo, c_lo)` -- the resampled array plus the source pixel
    its (0, 0) came from -- or an empty array when the window falls entirely
    outside the frame, which happens near closest approach where the centre
    point is thousands of pixels off the source.

    Shared by `crop_resize` and the rotated path in `place_on_canvas`, which
    differ only in how far they must reach: a rotated output square reaches
    sqrt(2) further into the source than an axis-aligned one.
    """
    filter_name = filter_name or config.SCALE_RESAMPLE_FILTER
    resample = getattr(Image.Resampling, filter_name)
    r_lo = max(0, int(math.floor(center_row - reach)))
    r_hi = min(image.shape[0], int(math.ceil(center_row + reach)))
    c_lo = max(0, int(math.floor(center_col - reach)))
    c_hi = min(image.shape[1], int(math.ceil(center_col + reach)))
    if r_hi <= r_lo or c_hi <= c_lo:
        return np.zeros((0, 0), dtype=np.float32), r_lo, c_lo

    crop = np.ascontiguousarray(image[r_lo:r_hi, c_lo:c_hi], dtype=np.float32)
    out_h = max(1, int(round((r_hi - r_lo) * zoom)))
    out_w = max(1, int(round((c_hi - c_lo) * zoom)))
    scaled = np.asarray(
        Image.fromarray(crop, mode="F").resize((out_w, out_h), resample), dtype=np.float32
    )
    return scaled, r_lo, c_lo


def rotate_relative(dx: float, dy: float, rotation_deg: float) -> tuple[float, float]:
    """How a point offset `(dx, dy)` from the placement centre lands on the
    canvas once `place_on_canvas`'s rotation is applied, in isolation from the
    crop/zoom/paste machinery around it.

    `(dx, dy)` and the return value are both canvas px in image convention
    (x=col, y=row-down) -- the same convention `place_on_canvas`'s own
    `rotation_deg` and `notebook_helpers.limb_ellipse_points`'s `pole_pa_deg`
    use. Exists so anything that draws *in agreement with* a placed frame
    without placing an actual image (the annotation tool's predicted limb
    ellipse) uses this instead of a second copy of the rotation sense
    (`KI-33`) -- `test_rotation_sense_is_counter_clockwise_with_the_row_flip`
    is the proof this agrees with `place_on_canvas` itself, not just with its
    own algebra.
    """
    if not rotation_deg:
        return dx, dy
    th = math.radians(rotation_deg)
    cos_t, sin_t = math.cos(th), math.sin(th)
    return cos_t * dx + sin_t * dy, -sin_t * dx + cos_t * dy


def place_on_canvas(
    image: np.ndarray,
    zoom: float,
    rotation_deg: float,
    center_row: float,
    center_col: float,
    canvas: int | None = None,
    filter_name: str | None = None,
    fill: float = 0.0,
) -> np.ndarray:
    """Crop, scale and rotate the source onto the canvas.

    `center_row/col` is the source pixel placed at the canvas centre; the frame
    is then rotated about that point by `rotation_deg`, measured like a position
    angle (counter-clockwise from image-right, row axis flipped).

    Two resampling steps, not one, and deliberately so. A single affine would be
    nicer, but PIL's `transform` supports only NEAREST/BILINEAR/BICUBIC and
    samples pointwise -- using it to *reduce* (regime A runs at zoom 0.66) would
    alias, because unlike `resize` it does not widen the filter support. So:

        1. `resize` with Lanczos, which filters correctly in both directions;
        2. an affine rotation at 1:1, which cannot alias since it neither
           enlarges nor reduces.

    When `rotation_deg == 0` step 2 is skipped entirely, so the unrotated
    recipes are byte-identical to the plain crop-then-resize path.

    The returned canvas is float32 and has NOT been rescaled, so `fill` -- what
    the uncovered area holds -- must be the caller's `p01`, not 0. See
    `paste_on_canvas` and KI-22.
    """
    canvas = canvas if canvas is not None else config.EXPORT_CANVAS_SIZE
    blank = np.full((canvas, canvas), fill, dtype=np.float32)

    if not rotation_deg:
        scaled, offset = crop_resize(image, zoom, center_row, center_col, canvas, filter_name)
        if scaled.size == 0:
            return blank
        return paste_on_canvas(scaled, offset, fill=fill, canvas_size=canvas)

    # A rotated output square reaches sqrt(2) further into the source.
    reach = (canvas / 2.0) * math.sqrt(2.0) / zoom + scale_schedule.crop_margin_px(zoom)
    scaled, r_lo, c_lo = _crop_and_scale(image, zoom, center_row, center_col, reach, filter_name)
    if scaled.size == 0:
        return blank

    # centre point, in scaled-crop coordinates
    cu = (center_col - c_lo) * zoom
    cv = (center_row - r_lo) * zoom

    th = math.radians(rotation_deg)
    cos_t, sin_t = math.cos(th), math.sin(th)
    half = canvas / 2.0
    a, b = cos_t, -sin_t
    d, e = sin_t, cos_t
    c = cu - half * (a + b)
    f = cv - half * (d + e)
    out = Image.fromarray(scaled, mode="F").transform(
        (canvas, canvas),
        Image.Transform.AFFINE,
        (a, b, c, d, e, f),
        resample=Image.Resampling.BICUBIC,
        fillcolor=fill,
    )
    return np.asarray(out, dtype=np.float32)


def is_clipped(offset: tuple[int, int], src_shape=None) -> bool:
    """Whether any of the source falls outside the canvas at this offset."""
    src_h, src_w = src_shape or (config.EXPORT_SOURCE_SIZE, config.EXPORT_SOURCE_SIZE)
    r0, c0 = offset
    canvas_size = config.EXPORT_CANVAS_SIZE
    return r0 < 0 or c0 < 0 or r0 + src_h > canvas_size or c0 + src_w > canvas_size


# --------------------------------------------------------------------------
# recipes: each supplies only where the source sits on the canvas
# --------------------------------------------------------------------------


class Placement(NamedTuple):
    """How one frame is laid on the canvas.

    `center_row/col` is the source pixel that lands at the canvas centre --
    Saturn's predicted position, or the frame centre where the pointing is
    untrusted. Recipes differ in nothing else.
    """

    zoom: float
    rotation_deg: float
    center_row: float
    center_col: float


def _source_center() -> float:
    return (config.EXPORT_SOURCE_SIZE - 1) / 2.0


def place_basic(row) -> Placement:
    c = _source_center()
    return Placement(1.0, 0.0, c, c)


def _place_saturn_centered(row) -> Placement | None:
    keys = row.keys()
    if "saturn_col" not in keys or row["saturn_col"] is None or row["saturn_row"] is None:
        return None
    if "has_pointing" in keys and not row["has_pointing"]:
        return None
    return Placement(1.0, 0.0, row["saturn_row"], row["saturn_col"])


def _place_saturn_centered_scaled(row) -> Placement | None:
    """The composed geometry, unrotated.

    Consumes `Transform.zoom` and `Transform.center_row/col` (from
    `FrameSequence.row`); ignores `Transform.rotation_deg`.
    """
    keys = row.keys()
    if "zoom" not in keys or row["zoom"] is None or row["center_row"] is None:
        return None
    return Placement(float(row["zoom"]), 0.0, row["center_row"], row["center_col"])


def _place_saturn_stabilized(row) -> Placement | None:
    """As saturn_centered_scaled, plus de-rotation so Saturn's pole stands up.

    Consumes every `Transform` field: `zoom`, `rotation_deg`, `center_row/col`.
    """
    base = _place_saturn_centered_scaled(row)
    if base is None:
        return None
    rot = row["rotation_deg"] if "rotation_deg" in row.keys() else None
    return base._replace(rotation_deg=float(rot or 0.0))


RECIPES = {
    "basic": place_basic,
    "saturn_centered": _place_saturn_centered,
    "saturn_centered_scaled": _place_saturn_centered_scaled,
    "saturn_stabilized": _place_saturn_stabilized,
}


def crop_resize(
    image: np.ndarray,
    zoom: float,
    center_row: float,
    center_col: float,
    canvas: int | None = None,
    filter_name: str | None = None,
) -> tuple[np.ndarray, tuple[int, int]]:
    """Resample the visible part of the source, returning it and its paste offset.

    Only canvas/zoom source pixels can ever appear, so at high zoom this touches
    a small fraction of the frame -- ~150x fewer pixels than resizing the whole
    source and cropping afterwards.

    The crop carries a filter margin (scale_schedule.crop_margin_px). That margin
    is *real image data*, not padding, and is deliberately not trimmed: pasted at
    the returned offset it falls outside the canvas, which is precisely how the
    resampling artifacts at the array edges are kept off-screen.

    Resampling happens in float32, before the percentile rescale, because
    resampling models a linear-radiance process while the rescale clips.
    """
    canvas = canvas if canvas is not None else config.EXPORT_CANVAS_SIZE
    reach = (canvas / 2.0) / zoom + scale_schedule.crop_margin_px(zoom)
    resized, r_lo, c_lo = _crop_and_scale(image, zoom, center_row, center_col, reach, filter_name)
    if resized.size == 0:
        return resized, (0, 0)
    half = canvas / 2.0
    offset = (
        int(round(half + (r_lo - center_row) * zoom)),
        int(round(half + (c_lo - center_col) * zoom)),
    )
    return resized, offset


def _annotate(
    img: Image.Image,
    font: ImageFont.FreeTypeFont,
    lines: list[str],
    bg_color: tuple[int, int, int] | None = None,
    colors: list[tuple[int, int, int]] | None = None,
) -> None:
    """Draw `lines` at ANNOTATE_POS_XY, one per row.

    `bg_color` draws a solid box behind the text block first, sized to fit --
    for a frame number meant to be read while a video is scrubbing rather than
    paused, legibility against an arbitrary (possibly bright) background beats
    a subtle overlay. `colors` lets one line (e.g. a problem flag) stand out
    from the rest; it defaults to ANNOTATE_COLOR for every line, unchanged from
    before this parameter existed.
    """
    draw = ImageDraw.Draw(img)
    x, y = config.ANNOTATE_POS_XY
    colors = colors or [config.ANNOTATE_COLOR] * len(lines)
    line_h = font.size + 2
    if bg_color is not None:
        pad = config.TRIAGE_ANNOTATE_BG_PADDING
        widths = [draw.textlength(line, font=font) for line in lines]
        draw.rectangle(
            (x - pad, y - pad, x + max(widths) + pad, y + line_h * len(lines) + pad),
            fill=bg_color,
        )
    for line, color in zip(lines, colors, strict=True):
        draw.text((x, y), line, fill=color, font=font)
        y += line_h


# --------------------------------------------------------------------------
# frame selection
# --------------------------------------------------------------------------


def render_dwell_canvas(image: np.ndarray, stretch: str, zoom: float = 1.0) -> np.ndarray:
    """A dwell still on the export canvas: source-centred, unzoomed, unrotated.

    Identity placement is deliberate. These frames are at closest approach where
    Saturn overfills the field, so the scale schedule's zoom is meaningless and
    the SPICE centre is often off-frame -- the same reasoning that made
    `passthrough_images.json` exist, which this replaced outright (KI-13).

    The stretch is named per still rather than taken from `histogram_norm`,
    because most of these frames have no `histogram_norm` row (they were
    excluded) and because the close-in ones render black under p1/p99. That is
    the hand-tuning the dwell section is allowed, and it is confined to it.
    """
    from voyager_flyby import triage

    fn = triage.STRETCH_BY_NAME.get(stretch)
    if fn is None:
        raise ValueError(
            f"unknown dwell stretch {stretch!r}; choices are: {', '.join(triage.STRETCH_BY_NAME)}"
        )
    v = fn(image)
    if zoom != 1.0:
        size = max(1, int(round(v.shape[0] * zoom)))
        v = np.asarray(
            Image.fromarray(v, mode="L").resize(
                (size, size), getattr(Image.Resampling, config.SCALE_RESAMPLE_FILTER)
            )
        )
    half = (config.EXPORT_CANVAS_SIZE - v.shape[0]) // 2
    return paste_on_canvas(v, (half, half))


# --------------------------------------------------------------------------
# the run manifest
# --------------------------------------------------------------------------

MANIFEST_COLUMNS = (
    "frame",
    "product_id",
    "image_time",
    "instrument",
    "filter_name",
    "kind",
    "centering",
    "stretch",
    "hold_index",
)


class FrameManifest:
    """`frames.csv`: which source frame every output frame came from.

    One row per *output* frame, so a frame number resolves by lookup and not by
    arithmetic -- including inside a dwell hold, where 90 consecutive PNGs share
    one product_id and differ only in `hold_index`.

    It exists because frame numbers stop resolving the moment the database moves
    on: every index quoted in turns/11/brief.md was invalidated by the very
    rebuild that added this file. A render should carry its own index.

    One file per run rather than per recipe: numbering is identical across the
    recipes in a --compare run, which is the property that makes comparing them
    honest.

    Rows are written and flushed as frames are emitted, so a run that dies
    part-way still leaves a usable record of what it did write.
    """

    def __init__(self, path: Path):
        self.path = path
        self._fh = path.open("w", newline="")
        self._writer = csv.writer(self._fh)
        self._writer.writerow(MANIFEST_COLUMNS)
        self.rows = 0

    def write(
        self,
        frame: int,
        product_id: str,
        image_time,
        instrument: str | None,
        filter_name: str | None,
        kind: str,
        centering: str | None = "",
        stretch: str = "pipeline",
        hold_index: int = 0,
    ) -> None:
        stamp = ""
        if image_time is not None:
            stamp = image_time.astimezone(UTC).replace(tzinfo=None).isoformat() + "Z"
        self._writer.writerow(
            [
                f"{frame:05d}",
                product_id,
                stamp,
                (instrument or "").split(" - ")[-1],
                filter_name or "",
                kind,
                centering or "",
                stretch,
                hold_index,
            ]
        )
        self.rows += 1
        self._fh.flush()

    def close(self) -> None:
        self._fh.close()


def dwell_insertion_point(frames: list[sqlite3.Row]) -> int | None:
    """Which frame index the dwell section is spliced before, or None.

    The dwell section replaces the timelapse between the window's two endpoints,
    so it only belongs in a render whose frame list actually **straddles** the
    window -- there must be a frame at or before the start and one at or after
    the end. `--limit`, `--since` and `--until` can produce a list that does not.

    Returning None for those, rather than an index, is what stops the section
    being silently dropped (`--limit 300`: every frame precedes the window, so
    the old code computed an index the loop never reached) or emitted in the
    wrong place (`--since 1980-11-20`: no frame precedes the window, so the old
    code spliced 15 s of closest-approach stills onto the *front* of a
    departure-only clip).

    Straddling also guarantees the returned index is reachable: frame selection
    (`placement.select_rows`) has already dropped everything strictly inside the
    window, so the frame at
    this index is the first one at or after the window's end.
    """
    before = sum(1 for r in frames if r["image_time"] <= config.DWELL_WINDOW_START)
    after = any(r["image_time"] >= config.DWELL_WINDOW_END for r in frames)
    return before if before and after else None


def select_frames(
    conn: sqlite3.Connection,
    limit: int | None = None,
    since: str | None = None,
    until: str | None = None,
) -> list[dict]:
    """The export frame list, with `register` folded into the centre and the
    hand override **not** applied -- a compatibility wrapper (turn 35).

    Frame selection (is_used, camera-by-date, `EXPORT_EXCLUDED_FILTERS`,
    `since`/`until`, the dwell cut, the unnormalized-frame and nothing-to-export
    errors, `limit`) now lives in `placement.FrameSequence`; this returns its
    rows from `source="register"` composed `upto="position"`, the same centre as the old SQL fold
    (`center_row + COALESCE(register.drow, 0.0)`) on any row whose stamps are
    current, because the stage writes `drow = canvas_drow / zoom`. Rows are dicts
    rather than `sqlite3.Row`s; both support `r["x"]` and `r.keys()`.

    Kept for the parked callers (`experiments/synth_render.py`,
    `src/analysis/notebook_centering.py`). New code uses `FrameSequence`
    directly.
    """
    seq = FrameSequence.load(conn, limit=limit, since=since, until=until, source="register")
    return [seq.row(pid, upto="position") for pid in seq]


def preview_transform(base_row) -> Transform:
    """The geometry the annotation tool displays a frame at: a row composed
    `upto="position"`, with a NULL zoom read as 1 and a NULL rotation as 0.

    The tool's deltas are authored against exactly this, so the save path
    (delta -> pin), the edit-state path (pin -> delta) and the preview
    (`effective_geometry`) all build it here -- the conversions invert each
    other only if they agree on the zoom the delta is in.
    """
    return Transform(
        base_row["zoom"] or 1.0,
        base_row["rotation_deg"] or 0.0,
        base_row["center_row"],
        base_row["center_col"],
    )


def effective_geometry(base_row, override_row) -> dict:
    """`base_row`'s placement adjusted by an override, through
    `placement.compose` -- the annotation tool's preview path.

    `base_row` is a frame composed `upto="position"` (`FrameSequence.row`), or
    a candidate not-yet-saved edit state shaped the same way. `override_row`
    is one of:

    * a stored, **pin-form** `register_override` row (it has
      `pin_center_row`): its absolute centre and rotation/scale deltas, read
      by `placement.pin_from_row` -- the same read `FrameSequence` does;
    * the tool's candidate edit, a **delta** (`canvas_drow/dcol` in px at
      `base_row`'s zoom, plus rotation and scale deltas), made a `Pin` by
      `placement.pin_from_delta`;
    * None.

    Either way the pin is applied by `compose`, so the tool's preview and
    `run_export` share one formula, not two that can drift (`KI-33`).

    `base_row` is treated as the base: a stored pin that sets a rotation is
    added to `base_row`'s rotation. That is the film's rule only when `base_row`
    carries no rotation correction, so the annotation tool takes a stored pin's
    placement from `FrameSequence.row(upto="override")` instead (turn 40) and
    uses this for candidate deltas, whose rotation is relative to what it shows.

    A NULL zoom reads as 1 and a NULL rotation as 0, as this function always
    has. Returns `{center_row, center_col, zoom, rotation_deg}`.
    """
    at = preview_transform(base_row)
    pin = None
    if override_row is not None:
        if "pin_center_row" in override_row.keys():
            pin = pin_from_row(override_row)
        else:
            pin = pin_from_delta(
                at,
                override_row["canvas_drow"],
                override_row["canvas_dcol"],
                override_row["rotation_delta_deg"],
                override_row["scale_factor"],
            )
    t = compose(at, None, pin, upto="override")
    return {
        "center_row": t.center_row,
        "center_col": t.center_col,
        "zoom": t.zoom,
        "rotation_deg": t.rotation_deg,
    }


# --------------------------------------------------------------------------
# stale inputs (turn 35 brief §5.4)
# --------------------------------------------------------------------------

# The pipeline stages each recipe actually consumes. `basic` reads only the
# brightness thresholds; `saturn_centered` adds SPICE's predicted centre; the
# scaled recipes read the composed geometry -- the base, the rotation fix and
# the ORB position solve (turn 40; `register` no longer places the film) -- and
# nothing from spice_geometry directly (spice reaches them through the base,
# whose own staleness the pipeline handles when the base is rebuilt). Every ORB
# stage is listed, not just `orb_solve`, so a stale one upstream is named.
ALIGN_STAGES = (
    "orb_features",
    "orb_blemishes",
    "orb_matches",
    "rotation_fix",
    "orb_links",
    "orb_solve",
)
RECIPE_STAGES = {
    "basic": ("normalize",),
    "saturn_centered": ("normalize", "spice"),
    "saturn_centered_scaled": ("normalize", "saturn_centered_scaled", *ALIGN_STAGES),
    "saturn_stabilized": ("normalize", "saturn_centered_scaled", *ALIGN_STAGES),
}

# Recipes that compose the geometry layers, so every frame needs a row in each.
GEOMETRY_RECIPES = {"saturn_centered_scaled", "saturn_stabilized"}

STALE_BANNER = "STALE INPUTS: see stale.txt"


class StaleInputs(RuntimeError):
    """The export's inputs are stale or incomplete; `problems` lists them.

    `inv export` prints them and exits non-zero; `--allow-stale` renders
    anyway, writing them to `stale.txt` and burning `STALE_BANNER` into every
    frame.
    """

    def __init__(self, problems: list[str]):
        super().__init__(
            "the export's inputs are stale or incomplete (re-run the stages named, or pass "
            "--allow-stale to render anyway with a banner on every frame):\n  "
            + "\n  ".join(problems)
        )
        self.problems = problems


def input_problems(conn: sqlite3.Connection, seq: FrameSequence, recipes: list[str]) -> list[str]:
    """Why this render's inputs cannot be trusted, as human-readable lines.

    Read-only (`pipeline.freshness` never dirties). For every stage the
    recipes consume: a config change since the stage was recorded, stale
    consumed-input stamps, and pending work -- the last two restricted to the
    frames in *this* render, so `--limit`/`--since` judge only what they show.
    For the geometry recipes, also every frame without a base, a rotation-fix
    or an `orb_solve` row. Empty when the render can be trusted.
    """
    from voyager_flyby import pipeline

    names: list[str] = []
    for recipe in recipes:
        names += [n for n in RECIPE_STAGES[recipe] if n not in names]
    frames = set(seq)
    n = len(frames)

    out = []
    for s in pipeline.freshness(conn, names):
        if s.kind == "config":
            out.append(f"{s.stage}: {s.reason} (since its rows were computed)")
            continue
        ids = [p for p in s.product_ids if p in frames]
        if s.product_ids == (pipeline.STAGE_SCOPED,):
            out.append(f"{s.stage}: {s.reason}")
        elif ids:
            out.append(
                f"{s.stage} [{s.kind}]: {s.reason} -- {len(ids)} of this render's {n} frame(s), "
                f"e.g. {', '.join(ids[:3])}"
            )
    if GEOMETRY_RECIPES & set(recipes):
        no_base = [pid for pid in seq if seq.transform(pid, upto="base") is None]
        no_rot = [pid for pid in seq if seq.rotation_delta(pid) is None]
        no_pos = [pid for pid in seq if seq.position_delta(pid) is None]
        for what, ids in (
            ("saturn_centered_scaled (base)", no_base),
            ("rotation_fix", no_rot),
            ("orb_solve (position)", no_pos),
        ):
            if ids:
                out.append(
                    f"{len(ids)} of this render's {n} frame(s) have no {what} row, "
                    f"e.g. {', '.join(ids[:3])}"
                )
    return out


def _dir_bytes(path: Path) -> int:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def ffmpeg_exe() -> str:
    """The ffmpeg binary: system PATH first, then a pip-provided static build.

    Frames are already on disk when this is called, so failing here should not
    look like the render failed -- hence the explicit message about both ways to
    supply ffmpeg and the note that the PNGs survive.
    """
    import shutil

    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        pass
    raise RuntimeError(
        "ffmpeg not found. Install it system-wide (`sudo apt install ffmpeg`) or add a "
        "bundled build (`uv add imageio-ffmpeg`). The rendered PNG frames are already "
        "written, so re-running the export is not necessary -- encode them directly."
    )


def _render_dwell_section(
    entries: list[dwell.DwellEntry],
    index: int,
    frame_dirs: dict[str, Path],
    recipes: list[str],
    images_dir: Path,
    annotate: bool,
    font,
    manifest: FrameManifest | None = None,
    meta: dict | None = None,
    triage: bool = False,
    banner: str | None = None,
) -> int:
    """Emit the held stills. Returns the last output frame index written.

    A still is rendered once and its PNG copied for the remaining frames of its
    hold. Re-rendering identical pixels 89 more times would cost minutes per
    still and change nothing; ffmpeg still sees a gapless numbered sequence, so
    no concat demuxer and no variable frame rate are involved.
    """
    import shutil

    for entry in entries:
        with open(pickle_path(images_dir, entry.product_id), "rb") as f:
            image = pickle.load(f)
        canvas_arr = render_dwell_canvas(image, entry.stretch, entry.zoom)
        img = Image.fromarray(canvas_arr, mode="L")
        if annotate or triage:
            img = img.convert("RGB")
            lines = [
                f"frame {index + 1:05d}  DWELL",
                f"hold  {entry.hold_seconds:g}s  [{entry.stretch}]",
                f"pid   {entry.product_id}",
            ]
            colors = [config.ANNOTATE_COLOR] * len(lines)
            if banner:
                lines.append(banner)
                colors.append(config.TRIAGE_FLAG_COLOR)
            bg = config.TRIAGE_ANNOTATE_BG_COLOR if triage else None
            _annotate(img, font, lines, bg_color=bg, colors=colors)
        count = entry.frame_count(config.EXPORT_FRAMERATE)
        for recipe in recipes:
            first = frame_dirs[recipe] / f"image_{index + 1:05d}.png"
            img.save(first)
            for k in range(1, count):
                shutil.copyfile(first, frame_dirs[recipe] / f"image_{index + 1 + k:05d}.png")
        if manifest is not None:
            row = (meta or {}).get(entry.product_id)
            for k in range(count):
                manifest.write(
                    frame=index + 1 + k,
                    product_id=entry.product_id,
                    image_time=row["image_time"] if row else None,
                    instrument=row["instrument_name"] if row else "",
                    filter_name=row["filter_name"] if row else "",
                    kind="dwell",
                    centering="identity",
                    stretch=entry.stretch,
                    hold_index=k,
                )
        index += count
    return index


def place_frame(row, recipe: str, image: np.ndarray, v_native: np.ndarray | None = None):
    """One film frame placed on the canvas as `recipe` places it in the video:
    (uint8 canvas, fell back to source-centred, clipped at the canvas edge).
    `v_native` is `image` already rescaled, when the caller has it."""
    placement = RECIPES[recipe](row)
    is_fallback = placement is None
    if placement is None:
        placement = place_basic(row)

    half = config.EXPORT_CANVAS_SIZE / 2.0
    offset = (
        int(round(half - placement.zoom * placement.center_row)),
        int(round(half - placement.zoom * placement.center_col)),
    )
    was_clipped = is_clipped(offset, (config.EXPORT_SOURCE_SIZE,) * 2)

    if placement.zoom == 1.0 and not placement.rotation_deg:
        # Already uint8, so the canvas's own 0 is black.
        if v_native is None:
            v_native = rescale(image, row["p01"], row["p99"])
        canvas_arr = paste_on_canvas(v_native, offset)
    else:
        # Still float32 and un-rescaled, so the uncovered canvas must be
        # filled with p01 -- it is what rescales to 0. Filling with 0
        # instead put a frame-varying grey behind ~85% of every approach
        # and departure frame, and shipped (KI-22).
        placed = place_on_canvas(
            image,
            placement.zoom,
            placement.rotation_deg,
            placement.center_row,
            placement.center_col,
            fill=row["p01"],
        )
        canvas_arr = rescale(placed, row["p01"], row["p99"])
    return canvas_arr, is_fallback, was_clipped


def overlay_image(prior: np.ndarray, current: np.ndarray) -> Image.Image:
    """The frame before in red and this frame in green, added: where the two
    agree the picture is yellow, and a misplacement shows as red and green
    fringes. Both are canvases placed exactly as in the video."""
    rgb = np.zeros((*current.shape, 3), dtype=np.uint8)
    rgb[..., 0] = prior
    rgb[..., 1] = current
    return Image.fromarray(rgb, mode="RGB")


def run_export(
    name: str = "basic",
    annotate: bool = True,
    triage_annotate: bool = False,
    compare: bool = False,
    limit: int | None = None,
    since: str | None = None,
    until: str | None = None,
    conn: sqlite3.Connection | None = None,
    images_dir: Path | None = None,
    output_root: Path | None = None,
    run_ffmpeg: bool = True,
    dwell_sequence: list[dwell.DwellEntry] | None = None,
    resume: Path | str | None = None,
    allow_stale: bool = False,
    overlay: bool = True,
) -> Path:
    """Render the film (PNG frames + manifest, then ffmpeg).

    With `overlay` (the default) each film frame after the first also gets
    `overlay/overlay_<frame>.jpg` (`overlay_<recipe>/` with `compare`), numbered
    like its `image_<frame>.png`: the film frame before it in red and this one in
    green, both placed as in the video (`overlay_image`), captioned with both
    product ids. For leafing through to find a failed registration. The dwell
    stills, which are not placed, get none.

    Refuses stale or incomplete inputs (turn 35 brief §5.4): before anything is
    written, `input_problems` checks every stage the recipes consume, and any
    problem raises `StaleInputs`. `allow_stale=True` renders anyway, writing
    the problems to `<run_dir>/stale.txt` and adding `STALE_BANNER` to every
    frame's caption (annotation is forced on, as `triage_annotate` does).
    Every run writes `<run_dir>/override_review.txt` -- `product_id<TAB>reason`
    per hand override whose rotation/scale delta now sits on a different base
    (`FrameSequence.override_review`); empty when there are none.
    """
    recipes = ["basic", "saturn_centered"] if compare else [name]
    for recipe in recipes:
        if recipe not in RECIPES:
            raise ValueError(f"unknown export recipe {recipe!r}; recipes are: {', '.join(RECIPES)}")
    from voyager_flyby import db  # local import: connect() creates cache dirs

    conn = conn if conn is not None else db.connect()
    images_dir = Path(images_dir) if images_dir else config.IMAGES_DIR
    output_root = Path(output_root) if output_root else config.REPO_ROOT / "output"

    stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    label = "compare" if compare else name
    # `resume` re-enters an existing run directory and skips any frame whose PNG
    # is already there. The export is otherwise deliberately not resumable -- it
    # is untracked and overwrite-safe by timestamping -- but a full render is
    # ~35 minutes and an environment that cannot hold a process open that long
    # can never finish one, because each restart begins from zero.
    #
    # It is a restart, not a checkpoint: the frame list is recomputed and every
    # manifest row is rewritten, so a resumed run and an uninterrupted run
    # produce the same directory. If the database moved in between, delete the
    # directory rather than resuming into it -- frame numbering is positional.
    out_dir = Path(resume) if resume else output_root / f"export_{label}_{stamp}"
    if resume and not out_dir.is_dir():
        raise RuntimeError(f"cannot resume: {out_dir} does not exist")

    # Every layer -- base, rotation fix, ORB position and the hand override --
    # is composed by `placement.compose` inside the sequence; the film is the
    # one caller that asks for `upto="override"`. The annotation tool asks for
    # `upto="position"`, the geometry it overlays its candidate edit on.
    seq = FrameSequence.load(conn, limit=limit, since=since, until=until)
    frames = seq.rows  # metadata + base geometry; rendering uses seq.row(..., "override")
    if not frames:
        raise RuntimeError("no frames survived the camera-by-date and filter rules")

    # Stale or incomplete inputs stop the render before anything is written.
    problems = input_problems(conn, seq, recipes)
    if problems and not allow_stale:
        raise StaleInputs(problems)

    frame_dirs = {r: out_dir / (f"images_{r}" if compare else "images") for r in recipes}
    for d in frame_dirs.values():
        d.mkdir(parents=True, exist_ok=bool(resume))
    overlay_dirs = (
        {r: out_dir / (f"overlay_{r}" if compare else "overlay") for r in recipes}
        if overlay
        else {}
    )
    for d in overlay_dirs.values():
        d.mkdir(parents=True, exist_ok=True)
    print(f"[export] {len(frames)} frames, recipes: {', '.join(recipes)}")

    banner = None
    if problems:
        (out_dir / "stale.txt").write_text(
            "This render was made with --allow-stale. Its inputs had these problems:\n"
            + "".join(f"  {p}\n" for p in problems)
        )
        banner = STALE_BANNER
        if not triage_annotate:
            annotate = True  # the banner lives in the caption, so force one on
        print(f"[export] WARNING: rendering with {len(problems)} stale-input problem(s):")
        for p in problems:
            print(f"[export]   {p}")
        print(f"[export] listed in {out_dir / 'stale.txt'}; every frame carries the banner")
    review = seq.override_review()
    (out_dir / "override_review.txt").write_text("".join(f"{pid}\t{why}\n" for pid, why in review))
    if review:
        print(
            f"[export] {len(review)} hand override(s) listed for review in "
            f"{out_dir / 'override_review.txt'}"
        )
    pinned = sum(1 for pid in seq if seq.pin(pid) is not None)
    if pinned:
        print(f"[export] {pinned} frame(s) have a hand-corrected register_override")

    dwell_entries = dwell.load_sequence() if dwell_sequence is None else dwell_sequence
    problems = dwell.validate(dwell_entries, set(triage.dwell_ids()))
    # Check the pickles up front: discovering a missing one 6,000 frames into a
    # 20-minute render is the kind of failure this codebase has paid for before.
    problems += [
        f"{e.product_id}: no pickle at {pickle_path(images_dir, e.product_id)}"
        for e in dwell_entries
        if not pickle_path(images_dir, e.product_id).exists()
    ]
    if problems:
        raise RuntimeError("dwell sequence is invalid:\n  " + "\n  ".join(problems))
    dwell_meta: dict = {}
    if dwell_entries:
        dwell_meta = {
            r["product_id"]: r
            for r in conn.execute(
                "SELECT product_id, image_time, instrument_name, filter_name FROM image_metadata"
            )
        }
        times = {pid: r["image_time"] for pid, r in dwell_meta.items()}
        dwell_entries = dwell.sort_chronologically(dwell_entries, times)
    dwell_at = dwell_insertion_point(frames) if dwell_entries else None
    if dwell_entries and dwell_at is None:
        print(
            f"[export] WARNING: this frame list does not straddle the dwell window "
            f"({config.DWELL_WINDOW_START:%Y-%m-%d %H:%M} .. "
            f"{config.DWELL_WINDOW_END:%Y-%m-%d %H:%M}), so the "
            f"{len(dwell_entries)} held still(s) are NOT in this render. Expected "
            "when --limit / --since / --until narrow the film to one side of it."
        )
    elif dwell_entries:
        held = sum(e.frame_count(config.EXPORT_FRAMERATE) for e in dwell_entries)
        print(
            f"[export] dwell section: {len(dwell_entries)} still(s), "
            f"{dwell.total_seconds(dwell_entries):.0f}s = {held} frames, "
            f"inserted after video frame {dwell_at - 1}"
        )

    # --triage also shows each frame's good ORB links and its pinning-review kind
    link_review = {}
    if triage_annotate and "orb_solve" in {
        r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }:
        link_review = {
            r["product_id"]: (r["good_links"], r["review_kind"], r["pinned"])
            for r in conn.execute(
                "SELECT product_id, good_links, review_kind, pinned FROM orb_solve"
            )
        }

    font = _load_font() if annotate else None
    triage_font = _load_font(config.TRIAGE_ANNOTATE_FONT_SIZE) if triage_annotate else None
    fallbacks = dict.fromkeys(recipes, 0)
    clipped = dict.fromkeys(recipes, 0)
    skipped = 0
    started = time.monotonic()
    index = -1  # output frame counter; dwell stills consume several each
    manifest = FrameManifest(out_dir / "frames.csv")
    overlay_font = _load_font(config.TRIAGE_ANNOTATE_FONT_SIZE) if overlay else None
    # the previous film frame's caption-free canvas per recipe, for its overlay
    prev_canvas: dict[str, tuple[str, np.ndarray]] = {}
    film = list(seq)

    def _overlay_path(recipe: str, index: int) -> Path:
        return overlay_dirs[recipe] / f"overlay_{index:05d}.jpg"

    for position, pid in enumerate(seq):
        row = seq.row(pid, upto="override")
        if position == dwell_at:
            index = _render_dwell_section(
                dwell_entries,
                index,
                frame_dirs,
                recipes,
                images_dir,
                annotate,
                triage_font if triage_annotate else font,
                manifest,
                dwell_meta,
                triage=triage_annotate,
                banner=banner,
            )
        index += 1
        keys = row.keys()
        manifest.write(
            frame=index,
            product_id=row["product_id"],
            image_time=row["image_time"],
            instrument=row["instrument_name"],
            filter_name=row["filter_name"],
            kind="video",
            centering=row["centering"] if "centering" in keys else "",
        )
        if resume and all(
            (frame_dirs[r] / f"image_{index:05d}.png").exists()
            and (not overlay or position == 0 or _overlay_path(r, index).exists())
            for r in recipes
        ):
            skipped += 1
            prev_canvas = {}  # not placed this time; re-placed below if needed
            continue

        with open(pickle_path(images_dir, row["product_id"]), "rb") as f:
            image = pickle.load(f)
        # Unzoomed recipes share one rescale; zoomed ones resample first, since
        # resampling must happen in float before the percentile rescale clips.
        v_native = rescale(image, row["p01"], row["p99"])

        for recipe in recipes:
            canvas_arr, is_fallback, was_clipped = place_frame(row, recipe, image, v_native)
            if is_fallback:
                fallbacks[recipe] += 1
            if was_clipped:
                clipped[recipe] += 1

            if overlay and position > 0:
                if recipe not in prev_canvas:  # the frame before was skipped by --resume
                    before = seq.row(film[position - 1], upto="override")
                    with open(pickle_path(images_dir, before["product_id"]), "rb") as f:
                        before_image = pickle.load(f)
                    prev_canvas[recipe] = (
                        before["product_id"],
                        place_frame(before, recipe, before_image)[0],
                    )
                before_pid, before_arr = prev_canvas[recipe]
                over = overlay_image(before_arr, canvas_arr)
                _annotate(
                    over,
                    overlay_font,
                    [
                        f"frame {index:05d}   red: frame before, green: this frame",
                        f"this   {row['product_id']}",
                        f"before {before_pid}",
                    ],
                    bg_color=config.TRIAGE_ANNOTATE_BG_COLOR,
                    colors=[(255, 255, 255)] * 3,
                )
                over.save(_overlay_path(recipe, index), quality=90, subsampling=0)
            prev_canvas[recipe] = (row["product_id"], canvas_arr)

            img = Image.fromarray(canvas_arr, mode="L")
            if annotate or triage_annotate:
                img = img.convert("RGB")
                utc_naive = row["image_time"].astimezone(UTC).replace(tzinfo=None)
                lines = [
                    f"frame {index:05d}",
                    f"time  {utc_naive.isoformat()}Z",
                    f"pid   {row['product_id']}",
                ]
                colors = [config.ANNOTATE_COLOR] * len(lines)
                if banner:
                    lines.append(banner)
                    colors.append(config.TRIAGE_FLAG_COLOR)
                if triage_annotate:
                    # The two failure modes this loop already diagnoses, spelled
                    # out on the frame itself: many "problem frames" a triage
                    # pass turns up are explained the moment they're visible,
                    # with no notebook trip required.
                    flags = []
                    if row["product_id"] in link_review:
                        good, kind, pinned = link_review[row["product_id"]]
                        lines.append(f"links {good}" + ("  pinned" if pinned else ""))
                        colors.append(config.ANNOTATE_COLOR)
                        if kind:
                            flags.append(f"REVIEW: {kind.replace('_', ' ')}")
                    if is_fallback:
                        flags.append("FALLBACK: recipe placement failed, source-centred")
                    if was_clipped:
                        flags.append("CLIPPED: source runs past the canvas edge")
                    if flags:
                        lines += flags
                        colors += [config.TRIAGE_FLAG_COLOR] * len(flags)
                    _annotate(
                        img,
                        triage_font,
                        lines,
                        bg_color=config.TRIAGE_ANNOTATE_BG_COLOR,
                        colors=colors,
                    )
                else:
                    _annotate(img, font, lines, colors=colors)
            img.save(frame_dirs[recipe] / f"image_{index:05d}.png")

        if (position + 1) % PROGRESS_EVERY == 0:
            elapsed = time.monotonic() - started
            rate = (position + 1) / elapsed
            eta = (len(frames) - position - 1) / rate
            print(
                f"[export] {position + 1}/{len(frames)}  {rate:.1f} frame/s  eta {eta / 60:.1f} min"
            )

    manifest.close()
    elapsed = time.monotonic() - started
    print(f"[export] wrote {manifest.path} ({manifest.rows} rows)")
    if resume:
        print(f"[export] resumed into {out_dir.name}: {skipped} source frame(s) already present")
    print(
        f"[export] rendered {index + 1} output frames from {len(frames)} sources "
        f"x {len(recipes)} recipe(s) in {elapsed / 60:.1f} min "
        f"({len(frames) / elapsed:.1f} source/s)"
    )
    for recipe in recipes:
        print(
            f"[export]   {recipe}: {fallbacks[recipe]} source-centered fallback(s), "
            f"{clipped[recipe]} frame(s) clipped at the canvas edge"
        )

    if run_ffmpeg:
        exe = ffmpeg_exe()
        for recipe in recipes:
            video = out_dir / (f"video_{recipe}.mp4" if compare else "video.mp4")
            cmd = [
                exe,
                "-y",
                "-framerate",
                str(config.EXPORT_FRAMERATE),
                "-i",
                str(frame_dirs[recipe] / "image_%05d.png"),
                *config.EXPORT_FFMPEG_ARGS,
                str(video),
            ]
            print(f"[export] {' '.join(cmd)}")
            subprocess.run(cmd, check=True)
            print(f"[export] wrote {video}")

    print(f"[export] {out_dir} is {_dir_bytes(out_dir) / 1e9:.2f} GB")
    return out_dir
