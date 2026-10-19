"""Validating register's translation recovery against known synthetic ground
truth, across turn 27's whole 5,184-configuration grid (turn 29).

For every configuration: render a *predicted* image (as `synth-sweep`
already does), draw a random pixel translation, render a *true* image at
that shifted center, and run `register.select_shift` -- unmodified, no
`anchor` -- to recover the shift without ever being told what it was. No
real frame, no database. This tests the matching machinery itself across
the full geometric diversity already characterized, before spending any
effort on real-image mess (this session's own conclusion: realism matters
for CNN training data, not for matching real pixels directly, which already
carries its own real mess on one side of the comparison).

**A small amount of synthetic noise turned out to be necessary anyway --
discovered mid-build, not planned.** `register.prepare_working`'s robust
scale estimate (median absolute deviation) is exactly 0 whenever more than
half a patch is flat background, which real Voyager frames never are
(sensor read noise means even "empty" sky has some variance) but a
synthetic render's background is (every background pixel is exactly 0.0,
zero variance) -- and whenever that happens `prepare_working` returns an
all-zero patch, so `select_shift` reports "no usable pixels" regardless of
how much real Saturn content is actually in the frame. `NOISE_STD_DN`
below is the smallest fix that doesn't touch `register.py`: just enough
noise to break the exact degeneracy, not a calibrated sensor-noise model.
"""

from __future__ import annotations

import csv
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from voyager_flyby import config, register
from voyager_flyby.experiments import synth_render, synth_sweep

ERROR_LINE_PX = 16
ERROR_COLOR = (255, 80, 80)

# Smallest noise level found to reliably break prepare_working's exact-flat-
# background degeneracy (see module docstring) -- not a real sensor-noise
# calibration, just enough that a >50%-background frame's MAD scale comes
# out nonzero.
NOISE_STD_DN = 1.0


def translated_row(row: dict, dr: float, dc: float) -> dict:
    """A copy of `row` with the canvas re-centered by (dr, dc) px -- the same
    "predicted vs. true center" mechanism turns 25-27 already use for
    pointing offset, applied here to an unknown-to-the-detector shift
    instead of a swept parameter."""
    out = dict(row)
    out["saturn_row"] = row["saturn_row"] + dr
    out["saturn_col"] = row["saturn_col"] + dc
    return out


def to_gray(img: Image.Image) -> np.ndarray:
    return np.asarray(img.convert("L"), dtype=np.float32)


def add_noise_floor(gray: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """`gray` plus NOISE_STD_DN of Gaussian noise -- see the module
    docstring: without this, a well-framed render with >50% black sky
    background makes `register.prepare_working`'s scale estimate exactly 0,
    reporting "no usable pixels" regardless of how much real content the
    frame has."""
    return gray + rng.normal(0.0, NOISE_STD_DN, size=gray.shape).astype(np.float32)


def detect_translation(predicted: np.ndarray, true: np.ndarray) -> register.PairShift:
    """register.select_shift, called directly -- both arrays are already
    full-canvas, fixed-size renders, not a raw source frame needing
    `working_patch`'s extraction/zoom logic, so `prepare_working` is called
    on each directly with an all-valid mask (nothing in a synthetic render
    is GEOMA-padded or missing data)."""
    valid = np.ones_like(predicted)
    a = register.prepare_working(predicted, valid)
    b = register.prepare_working(true, valid)
    return register.select_shift(a, b)  # no anchor -- brief.md SS2


def run_one(params: dict, rng: np.random.Generator, pane_px: int) -> dict:
    row = synth_sweep.synthetic_row(
        params["distance_frac"],
        params["inclination_deg"],
        params["azimuth_deg"],
        params["roll_deg"],
        params["offset_row_frac"],
        params["offset_col_frac"],
        params["sun_elevation_deg"],
        pane_px,
    )
    dr, dc = rng.uniform(-config.SYNTH_TRANSLATION_MAX_PX, config.SYNTH_TRANSLATION_MAX_PX, size=2)

    predicted_img = synth_render.render_synthetic_pane(row, pane_px)
    true_img = synth_render.render_synthetic_pane(translated_row(row, dr, dc), pane_px)

    predicted_gray = add_noise_floor(to_gray(predicted_img), rng)
    true_gray = add_noise_floor(to_gray(true_img), rng)
    shift = detect_translation(predicted_gray, true_gray)

    return dict(
        **params,
        true_dr=float(dr),
        true_dc=float(dc),
        detected_dr=shift.drow,
        detected_dc=shift.dcol,
        error_dr=shift.drow - dr,
        error_dc=shift.dcol - dc,
        error_px=math.hypot(shift.drow - dr, shift.dcol - dc),
        agreement=shift.agreement,
        ok=shift.ok,
        reason=shift.reason,
        rank=shift.rank,
        predicted_img=predicted_img,
        true_img=true_img,
    )


def annotate(result: dict, pane_px: int) -> Image.Image:
    """Predicted | true, captioned with true/detected/agreement, plus a
    second, red line for the recovery error -- visible at a glance while
    scrolling, not just a number in the CSV."""
    base = synth_render.compose_side_by_side(
        result["predicted_img"],
        result["true_img"],
        pane_px,
        caption=(
            f"true=({result['true_dr']:+.1f},{result['true_dc']:+.1f})"
            f"  detected=({result['detected_dr']:+.1f},{result['detected_dc']:+.1f})"
            f"  agree={result['agreement']:.2f}"
        ),
    )
    sheet = Image.new("RGB", (base.width, base.height + ERROR_LINE_PX), "#181818")
    sheet.paste(base, (0, 0))
    d = ImageDraw.Draw(sheet)
    error_line = f"error={result['error_px']:.1f}px  ok={result['ok']}  {result['reason']}"
    d.text((6, base.height + 2), error_line, fill=ERROR_COLOR)
    return sheet


def corrected_row(
    row: dict, true_dr: float, true_dc: float, detected_dr: float, detected_dc: float
) -> dict:
    """The *true* frame, re-centered by undoing the **detected** shift rather
    than the true one -- so a correct detection re-renders it back to line
    up with `row`'s own (unshifted) framing, and any visible offset in the
    resulting pair is the residual detection error, not the injected shift
    itself (turn 29 follow-up: "apply the correction so that one image is
    the original image, and the other is randomly shifted + the detected
    correction")."""
    return translated_row(row, true_dr - detected_dr, true_dc - detected_dc)


def annotate_corrected(
    predicted_img: Image.Image, corrected_img: Image.Image, pane_px: int, r: dict
) -> Image.Image:
    """Predicted | true-corrected-by-detection, captioned with the detected
    shift and the residual (true-minus-detected) error -- if detection was
    good the two panes should look aligned; visible misalignment is exactly
    the residual, not the (possibly huge) injected shift."""
    base = synth_render.compose_side_by_side(
        predicted_img,
        corrected_img,
        pane_px,
        caption=(
            f"detected=({float(r['detected_dr']):+.1f},{float(r['detected_dc']):+.1f})"
            f"  residual=({float(r['error_dr']):+.1f},{float(r['error_dc']):+.1f})"
            f"  agree={float(r['agreement']):.2f}"
        ),
    )
    sheet = Image.new("RGB", (base.width, base.height + ERROR_LINE_PX), "#181818")
    sheet.paste(base, (0, 0))
    d = ImageDraw.Draw(sheet)
    error_line = f"residual={float(r['error_px']):.1f}px  ok={r['ok']}  {r['reason']}"
    d.text((6, base.height + 2), error_line, fill=ERROR_COLOR)
    return sheet


def reroll_corrected(
    out_dir: Path, pane_px: int | None = None, images_subdir: str = "images_corrected"
) -> Path:
    """Re-render turn 29's annotated images from an already-completed run's
    `results.csv`, without re-running detection: left pane is the original
    (predicted) render, right pane is the *true* frame re-rendered after
    undoing register's *detected* shift instead of the true one. A correct
    detection makes the two panes line back up; visible misalignment is the
    residual detection error, answering "should these look the same?" (they
    now should, when detection worked)."""
    pane_px = pane_px if pane_px is not None else config.SYNTH_PANE_PX
    with open(out_dir / "results.csv", newline="") as f:
        rows = list(csv.DictReader(f))

    images_dir = out_dir / images_subdir
    images_dir.mkdir(parents=True, exist_ok=True)

    for n, r in enumerate(rows, 1):
        row = synth_sweep.synthetic_row(
            float(r["distance_frac"]),
            float(r["inclination_deg"]),
            float(r["azimuth_deg"]),
            float(r["roll_deg"]),
            float(r["offset_row_frac"]),
            float(r["offset_col_frac"]),
            float(r["sun_elevation_deg"]),
            pane_px,
        )
        predicted_img = synth_render.render_synthetic_pane(row, pane_px)
        c_row = corrected_row(
            row,
            float(r["true_dr"]),
            float(r["true_dc"]),
            float(r["detected_dr"]),
            float(r["detected_dc"]),
        )
        corrected_img = synth_render.render_synthetic_pane(c_row, pane_px)

        annotate_corrected(predicted_img, corrected_img, pane_px, r).save(
            images_dir / r["filename"]
        )
        if n % 200 == 0 or n == len(rows):
            print(f"[synth-translation-detect-reroll] {n}/{len(rows)}")

    print(f"[synth-translation-detect-reroll] {len(rows)} images -> {images_dir}")
    return images_dir


_RESULT_FIELDS = (
    *[n for n, _ in synth_sweep.AXES],
    "true_dr",
    "true_dc",
    "detected_dr",
    "detected_dc",
    "error_dr",
    "error_dc",
    "error_px",
    "agreement",
    "ok",
    "reason",
    "rank",
    "filename",
)


def _write_csv(path: Path, rows: list[dict]) -> None:
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=_RESULT_FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row[k] for k in _RESULT_FIELDS})


def _write_summary(path: Path, rows: list[dict]) -> None:
    n = len(rows)
    ok_rows = [r for r in rows if r["ok"]]
    lines = [
        f"configurations: {n}",
        f"ok: {len(ok_rows)} ({100.0 * len(ok_rows) / n:.1f}%)",
        f"not ok: {n - len(ok_rows)} ({100.0 * (n - len(ok_rows)) / n:.1f}%)",
    ]
    if ok_rows:
        errs = sorted(r["error_px"] for r in ok_rows)

        def pct(p):
            return errs[min(len(errs) - 1, int(p * len(errs)))]

        lines += [
            "",
            "error_px among ok=True rows:",
            f"  median: {pct(0.5):.2f}",
            f"  p90:    {pct(0.9):.2f}",
            f"  max:    {errs[-1]:.2f}",
        ]
        for threshold in (1.0, 5.0, 20.0):
            frac = sum(1 for e in errs if e < threshold) / len(errs)
            lines.append(f"  fraction < {threshold:g}px: {100.0 * frac:.1f}%")
    path.write_text("\n".join(lines) + "\n")


def run(out_dir: Path, pane_px: int | None = None) -> Path:
    pane_px = pane_px if pane_px is not None else config.SYNTH_PANE_PX
    rng = np.random.default_rng(config.SYNTH_TRANSLATION_SEED)
    combos = synth_sweep.grid()

    images_dir = out_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for n, params in enumerate(combos, 1):
        result = run_one(params, rng, pane_px)
        fname = synth_sweep.filename_for(params)
        annotate(result, pane_px).save(images_dir / fname)
        row = {k: v for k, v in result.items() if k not in ("predicted_img", "true_img")}
        row["filename"] = fname
        rows.append(row)
        if n % 200 == 0 or n == len(combos):
            print(f"[synth-translation-detect] {n}/{len(combos)}")

    _write_csv(out_dir / "results.csv", rows)
    _write_summary(out_dir / "summary.txt", rows)
    print(f"[synth-translation-detect] {len(combos)} configurations -> {out_dir}")
    return out_dir
