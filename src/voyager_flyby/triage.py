"""Bad-image triage: render flagged frames several ways so a human can judge them.

`saturn_bad_images.json` records a verdict with no reason attached, and the
verdict is binary: a frame is excluded or it is not. That is too little
vocabulary. A frame can look wrong in the export for at least four unrelated
reasons -- the source is damaged, the normalizer collapsed, the SPICE pointing
is wrong, or nothing is wrong and it was flagged by mistake -- and telling those
apart needs the pixels, not a percentile.

So this renders each candidate five ways and writes a per-class contact sheet.
The stretches are chosen to fail differently from each other: if a frame is dark
under the pipeline stretch but shows Saturn under `flat`, the source is fine and
the normalizer is the problem. If it is empty under all five, it is empty.

Nothing here writes to the database or to the curated lists. It produces images
and an index for a person to look at; the hand-labelling stays hand-labelling.
"""

from __future__ import annotations

import csv
import json
import pickle
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from voyager_flyby import config, stretch

# Frames whose SPICE pointing is fresh (|pointing_dt_s| of a couple of seconds,
# so KI-7 does not describe them) but wrong by thousands of pixels. Three
# contiguous observation sequences; the sources are pristine.
#
# NOT the authoritative list any more, and must not be used as one. Turn 14
# detects the condition (`voyager_flyby.pointing_check`) and found a fourth
# sequence these twenty do not include, so the answer to "which frames are
# these?" is `saturn_centered_scaled.centering = 'contradicted'`, which also
# stores the evidence per row. Kept because grouping the sheets by a stable set
# keeps a review reproducible against a detector that may be retuned.
KNOWN_BAD_POINTING = frozenset(
    f"{c}_GEOMED"
    for c in (
        "C3355241 C3355459 C3355505 C3355511 C3355517 C3355523 C3355733 C3355739 "
        "C3355745 C3355751 C3357305 C3357307 C3357309 C3357311 C3357313 C3363949 "
        "C3363951 C3363953 C3363955 C3363957"
    ).split()
)

# Flagged while reviewing an export but captured by neither list: excluded from
# the video by EXPORT_EXCLUDED_FILTERS rather than by a judgement about the frame.
EXTRA_CANDIDATES = frozenset({"C3492821_GEOMED"})

PANEL_PX = 330
BORDER_MARGIN = config.NORMALIZE_BORDER_MARGIN_PX


# --------------------------------------------------------------------------
# stretches -- each maps float32 -> uint8, and each fails differently
# --------------------------------------------------------------------------


def _to_u8(v: np.ndarray, lo: float, hi: float) -> np.ndarray:
    if not hi > lo:
        return np.zeros(v.shape, np.uint8)
    return (np.clip((v - lo) / (hi - lo), 0.0, 1.0) * 255).astype(np.uint8)


def roi(a: np.ndarray) -> np.ndarray:
    """The frame minus the border the normalizer also excludes."""
    return stretch.border_roi(a, BORDER_MARGIN)


def stretch_pipeline(a: np.ndarray) -> np.ndarray:
    """What the export does today: linear between the ROI's 1st and 99th percentile.

    Calls the same function `normalize` writes `histogram_norm` with, rather
    than reimplementing it. This panel's whole value is being the baseline the
    other four are judged against, so it is worthless the moment it drifts from
    the stage — and it had its own copy of the percentile call until the
    pedestal floor was added.
    """
    lo, hi = stretch.percentile_thresholds(a)
    return _to_u8(a, lo, hi)


def stretch_wide(a: np.ndarray) -> np.ndarray:
    """Same family, upper threshold pushed out to the 99.9th percentile.

    This is the fix for a subject smaller than 1% of the frame. Saturn far away
    covers well under a hundredth of the ROI, so the pipeline's p99 lands on
    empty sky: the threshold collapses onto the noise and the background is
    stretched to full range while the subject clips. p99.9 lands on the subject
    instead. `KI-12` is this failure.

    Note the direction -- this makes a healthy frame *darker*, not brighter. It
    does not rescue a frame whose p99 was dragged up by a bright defect covering
    more than 1% of the ROI; `flat` is the panel for that one.
    """
    lo, hi = np.percentile(roi(a), [0.5, 99.9])
    return _to_u8(a, lo, hi)


def stretch_asinh(a: np.ndarray) -> np.ndarray:
    """Nonlinear: compresses the bright end so faint structure survives beside it.

    This is the stretch that shows stars and moons next to a well-exposed Saturn,
    which no single linear pair of thresholds can do.
    """
    r = roi(a)
    lo, hi = np.percentile(r, [40.0, 99.99])
    if not hi > lo:
        return np.zeros(a.shape, np.uint8)
    scaled = np.clip((a - lo) / (hi - lo), 0.0, None)
    v = np.arcsinh(scaled * 30.0) / np.arcsinh(30.0)
    return _to_u8(v, 0.0, 1.0)


def stretch_flat(a: np.ndarray) -> np.ndarray:
    """Background-subtracted: removes gradients, DC pedestals and broad bands.

    If a frame is unreadable under `pipeline` but readable here, the data is
    fine and what broke was the brightness model -- which is the single most
    useful distinction this whole tool draws.
    """
    bg = _boxblur(a, 101)
    d = a - bg
    lo, hi = np.percentile(roi(d), [1.0, 99.0])
    return _to_u8(d, lo, hi)


def stretch_equalize(a: np.ndarray) -> np.ndarray:
    """Global histogram equalization: the "is there anything here at all" panel.

    Maximally unfaithful and maximally revealing. A frame that is blank under
    this one is genuinely blank.
    """
    r = roi(a).ravel()
    edges = np.percentile(r, np.linspace(0.0, 100.0, 257))
    edges = np.maximum.accumulate(edges)
    if edges[-1] <= edges[0]:
        return np.zeros(a.shape, np.uint8)
    return np.clip(np.searchsorted(edges, a) - 1, 0, 255).astype(np.uint8)


STRETCHES: tuple[tuple[str, object], ...] = (
    ("pipeline p1/p99", stretch_pipeline),
    ("wide p0.5/p99.9", stretch_wide),
    ("asinh", stretch_asinh),
    ("flat-fielded", stretch_flat),
    ("equalized", stretch_equalize),
)

# Short names, so a checked-in JSON file can pick one per dwell still. The
# review sheet and the film then apply the identical function -- what you chose
# from is what you get.
STRETCH_BY_NAME = {
    "pipeline": stretch_pipeline,
    "wide": stretch_wide,
    "asinh": stretch_asinh,
    "flat": stretch_flat,
    "equalized": stretch_equalize,
}


# --------------------------------------------------------------------------
# statistics and classification
# --------------------------------------------------------------------------


def _boxblur(a: np.ndarray, n: int) -> np.ndarray:
    """Separable box blur via cumulative sums -- O(n) and numpy-only."""
    pad = n // 2
    out = a.astype(np.float64)
    for axis in (0, 1):
        p = np.pad(out, [(pad + 1, pad) if i == axis else (0, 0) for i in range(2)], mode="edge")
        c = np.cumsum(p, axis=axis)
        lo = np.take(c, np.arange(0, a.shape[axis]), axis=axis)
        hi = np.take(c, np.arange(n, a.shape[axis] + n), axis=axis)
        out = (hi - lo) / n
    return out.astype(np.float32)


@dataclass
class FrameStats:
    """Numbers that separate the failure modes. Raw, with no verdict baked in."""

    dyn: float  # p99 - p01 over the ROI: the pipeline's own working range
    noise: float  # median |adjacent-pixel difference|: the noise floor
    snr: float  # smooth structure / noise floor
    median: float  # DC level; strongly negative means a broken pedestal
    frac_top: float  # fraction of pixels at the maximum: saturation
    rowstep: float  # largest step in the row-mean profile / its own spread
    colstep: float
    band: float  # largest full-width readout step, in noise units
    row_profile: np.ndarray = field(repr=False)
    col_profile: np.ndarray = field(repr=False)


def frame_stats(a: np.ndarray) -> FrameStats:
    r = roi(a)
    p01, p99 = np.percentile(r, config.NORMALIZE_PERCENTILES)
    noise = float(np.median(np.abs(np.diff(r[::7, :], axis=1))))
    smooth = _boxblur(r[::4, ::4], 9)
    rows, cols = r.mean(axis=1), r.mean(axis=0)

    def step(profile: np.ndarray) -> float:
        """Sharpest jump in the profile, in units of its ordinary variation.

        Normalized by the *median* absolute step, not by the profile's standard
        deviation: a hard band inflates the standard deviation as much as it
        inflates the jump, so that version of the metric goes down when the
        defect gets worse. The median is unmoved by one large step.
        """
        sm = np.convolve(profile, np.ones(9) / 9, "valid")
        d = np.abs(np.diff(sm))
        return float(d.max() / (np.median(d) + 1e-6))

    def band(x: np.ndarray) -> float:
        """Largest step where *every* column jumps together, in noise units.

        This is what separates a readout band from Saturn's limb, which the
        mean-profile step could not: both put a big jump in the profile, but a
        limb moves only the columns it crosses, so the median across columns
        stays near zero, while a dropped or mis-levelled scan line moves the
        whole width at once.

        Measured on the frame interior, not the ROI. GEOMED's own curved black
        border also crosses every column, and including it fires the metric on
        perfectly healthy frames.
        """
        d = np.abs(np.median(np.diff(x, axis=0), axis=1))
        return float(d.max() / (noise + 1e-6))

    interior = a[150:850, 150:850]

    return FrameStats(
        dyn=float(p99 - p01),
        noise=noise,
        snr=float(smooth.std() / noise) if noise > 0 else float("inf"),
        median=float(np.median(r)),
        frac_top=float((r >= r.max() - 1e-6).mean()),
        rowstep=step(rows),
        colstep=step(cols),
        band=max(band(interior), band(interior.T)),
        row_profile=rows,
        col_profile=cols,
    )


# Every threshold below is read off the triage set against a 180-frame control
# sample of is_used frames, and each one is a place where the two populations
# actually separate:
#
#   stat       triage p5    control p5   control p1
#   snr             3.3          23.3         18.6
#   dyn             31           116          48
#   median        -154           -19          -26
#   frac_top      1.1e-06        1.1e-06      (p99 3.4e-05)
#
# `banded` is a weaker signal than the rest and is labelled as a grouping, not a
# verdict: at the threshold used (band > 10) it covers 40% of the triage set but
# still 15% of the control sample. The first two attempts were worse. A step in
# the row-mean profile does not work at all -- rowstep and colstep have the same
# distribution in both populations, because Saturn's limb is also a large step --
# and requiring every column to jump together only separates them once the
# measurement excludes GEOMED's own curved border, which likewise crosses the
# full width. The row and column profiles are drawn on every sheet so the call
# stays with the eye.
#
# Rules are coarse-to-fine -- a frame with no structure is blank whatever else
# is true of it -- and only frames that pass all of them reach `looks_ok`.
def classify(pid: str, s: FrameStats) -> str:
    if pid in KNOWN_BAD_POINTING:
        return "pointing"
    if s.snr < 8 and s.dyn < 100:
        return "blank"
    if s.frac_top > 1e-4:
        return "saturated"
    if s.snr < 15:
        return "low_signal"
    if s.band > 10:
        return "banded"
    if s.median < -60:
        return "dc_offset"
    return "looks_ok"


CLASS_NOTES = {
    "pointing": "source is fine; SPICE pointing is fresh but wrong by thousands of px",
    "blank": "no structure above the noise floor and almost no dynamic range",
    "saturated": "a large fraction of pixels sit at the frame maximum",
    "low_signal": "structure is barely above the noise floor",
    "banded": "a step crossing the full width: dropped or mis-levelled scan lines",
    "dc_offset": "large negative pedestal, which breaks a percentile stretch",
    "looks_ok": "nothing anomalous measured -- likely mis-flagged, needs an eye",
}


# --------------------------------------------------------------------------
# rendering
# --------------------------------------------------------------------------


def _thumb(v: np.ndarray) -> Image.Image:
    return Image.fromarray(v, "L").resize((PANEL_PX, PANEL_PX), Image.LANCZOS).convert("RGB")


def _profile_panel(s: FrameStats) -> Image.Image:
    """Row- and column-mean profiles: bands and dropouts are obvious here."""
    img = Image.new("RGB", (PANEL_PX, PANEL_PX), "#101010")
    d = ImageDraw.Draw(img)
    for prof, colour, y0 in (
        (s.row_profile, "#6cf", 8),
        (s.col_profile, "#fc6", PANEL_PX // 2 + 4),
    ):
        h = PANEL_PX // 2 - 20
        lo, hi = float(prof.min()), float(prof.max())
        rng = hi - lo if hi > lo else 1.0
        pts = [
            (int(i * (PANEL_PX - 8) / len(prof) + 4), int(y0 + h - (p - lo) / rng * h))
            for i, p in enumerate(prof)
        ]
        d.line(pts, fill=colour, width=1)
        d.text((6, y0 - 2), "row mean" if colour == "#6cf" else "col mean", fill=colour)
        d.text((PANEL_PX - 90, y0 - 2), f"[{lo:.0f},{hi:.0f}]", fill="#888")
    return img


def render_sheet(pid: str, a: np.ndarray, s: FrameStats, meta: dict, cls: str) -> Image.Image:
    """One sheet per candidate: five stretches, the profiles, and the numbers."""
    cols, rows = 3, 2
    head = 54
    sheet = Image.new("RGB", (cols * PANEL_PX, head + rows * (PANEL_PX + 16)), "#181818")
    d = ImageDraw.Draw(sheet)
    d.text((8, 6), f"{pid}    [{cls}]  {CLASS_NOTES.get(cls, '')}", fill="#ffe")
    d.text(
        (8, 22),
        f"{meta.get('image_time')}   {meta.get('instrument_name', '')[-12:]}   "
        f"{meta.get('filter_name')}   exp={meta.get('exposure_duration')}s   "
        f"scan={meta.get('scan_mode_id')} gain={meta.get('gain_mode_id')} "
        f"edit={meta.get('edit_mode_id')}",
        fill="#9cf",
    )
    d.text(
        (8, 38),
        f"dyn={s.dyn:.0f}  noise={s.noise:.1f}  snr={s.snr:.1f}  median={s.median:.0f}  "
        f"frac_top={s.frac_top:.2e}  band={s.band:.1f}  "
        f"rowstep={s.rowstep:.2f}  colstep={s.colstep:.2f}",
        fill="#8a8",
    )

    panels = [(label, _thumb(fn(a))) for label, fn in STRETCHES]
    panels.append(("row / col profiles", _profile_panel(s)))
    for k, (label, img) in enumerate(panels):
        x, y = (k % cols) * PANEL_PX, head + (k // cols) * (PANEL_PX + 16)
        d.text((x + 6, y + 2), label, fill="#ff0")
        sheet.paste(img, (x, y + 16))
    return sheet


# --------------------------------------------------------------------------
# runner
# --------------------------------------------------------------------------


def candidate_ids(conn: sqlite3.Connection) -> list[str]:
    """Every frame worth a second look.

    Four sources, unioned: everything the hand review has already labelled (so a
    verdict can be re-examined when the thing that caused it changes), the known
    bad-pointing sequences and the odd extra (both kept out of the export by
    something other than a verdict), and every frame inside the dwell window.

    The window is included explicitly rather than left to the fact that its 93
    frames happen to be labelled already: if the endpoints move, the sheets
    should follow them.
    """
    known = {r[0] for r in conn.execute("SELECT product_id FROM image_metadata")}
    ids = (
        set(load_labels())
        | set(KNOWN_BAD_POINTING)
        | set(EXTRA_CANDIDATES)
        | set(dwell_window_ids(conn))
    ) & known
    return sorted(ids)


def load_labels() -> dict:
    """The hand verdicts, or an empty dict if the file is not there yet."""
    path = config.IMAGE_QUALITY_LABELS_JSON
    if not path.exists():
        return {}
    return json.loads(path.read_text())["labels"]


def dwell_ids() -> list[str]:
    """Products the hand review flagged for the dwell section."""
    return sorted(p for p, v in load_labels().items() if v.get("dwell_candidate"))


def excluded_ids() -> list[str]:
    """Products the hand review rejected outright."""
    return sorted(p for p, v in load_labels().items() if v.get("verdict") == "bad")


def dwell_window_ids(conn: sqlite3.Connection) -> list[str]:
    """The frames the dwell section cuts out of the film.

    These are `is_used` frames that the camera rule would have rendered, lying
    strictly inside the dwell window. They have never been hand-reviewed --
    the triage set was the *bad* list, so every dwell candidate so far comes
    from previously-rejected images and none from here. Reviewing these is how
    the dwell section gets stills from the time it actually occupies.
    """
    from voyager_flyby.export import select_camera

    rows = conn.execute(
        "SELECT product_id, image_time, instrument_name FROM image_metadata "
        "WHERE is_used = 1 ORDER BY image_time"
    ).fetchall()
    return [
        r["product_id"]
        for r in rows
        if config.DWELL_WINDOW_START < r["image_time"] < config.DWELL_WINDOW_END
        and select_camera(r["image_time"], r["instrument_name"])
    ]


def run(
    conn: sqlite3.Connection,
    out_dir: Path,
    product_ids: list[str] | None = None,
    grouper: Callable[[str, FrameStats], str] | None = None,
) -> dict:
    """Render every candidate and write an index. Returns per-group counts.

    `grouper` chooses the subdirectory a sheet lands in, defaulting to the
    measured class. The dwell and excluded dumps pass their own -- the useful
    grouping there is "did I pick this one", not "what is wrong with it" -- and
    the sheet itself is identical either way, which is the point: one renderer,
    three audiences.
    """
    pids = product_ids if product_ids is not None else candidate_ids(conn)
    group = grouper or classify
    out_dir.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    index: list[dict] = []

    for n, pid in enumerate(pids, 1):
        pkl = config.IMAGES_DIR / f"{pid}.pkl"
        if not pkl.exists():
            print(f"[triage] WARNING: {pid} has no pickle; skipping")
            continue
        a = pickle.loads(pkl.read_bytes()).astype(np.float32)
        s = frame_stats(a)
        cls = group(pid, s)
        row = conn.execute(
            "SELECT image_time, instrument_name, filter_name, exposure_duration, "
            "scan_mode_id, gain_mode_id, edit_mode_id FROM image_metadata WHERE product_id=?",
            (pid,),
        ).fetchone()
        meta = dict(row) if row else {}

        (out_dir / cls).mkdir(exist_ok=True)
        render_sheet(pid, a, s, meta, cls).save(out_dir / cls / f"{pid}.png")
        counts[cls] = counts.get(cls, 0) + 1
        index.append(
            {
                "product_id": pid,
                "klass": cls,
                "image_time": meta.get("image_time"),
                "instrument_name": meta.get("instrument_name"),
                "filter_name": meta.get("filter_name"),
                "exposure_duration": meta.get("exposure_duration"),
                "dyn": round(s.dyn, 1),
                "noise": round(s.noise, 2),
                "snr": round(s.snr, 1),
                "median": round(s.median, 1),
                "frac_top": f"{s.frac_top:.3e}",
                "band": round(s.band, 2),
                "rowstep": round(s.rowstep, 3),
                "colstep": round(s.colstep, 3),
                "verdict": "",
            }
        )
        if n % 25 == 0:
            print(f"[triage] {n}/{len(pids)}")

    with (out_dir / "index.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(index[0].keys()))
        w.writeheader()
        w.writerows(index)
    return counts
