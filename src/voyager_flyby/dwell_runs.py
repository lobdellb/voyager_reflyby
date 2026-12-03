"""Dwell candidates grouped into runs of consecutive shots, with colour stills (turn 44).

A review output, not a stage: `inv dwell-runs` writes `output/dwell-runs/`,
one directory per run, frames named in capture order, and a colour still for
every **colour set** inside a run.

- A **run** is consecutive dwell candidates from one camera with no gap over
  `DWELL_RUN_MAX_GAP_S`.
- A **colour set** grows through a run while the next frame is within
  `COLOUR_MAX_DT_S` of the set's first frame, aimed within
  `DWELL_COLOUR_MAX_AIM_PX` of it, and not a repeat of a colour filter already
  in it. CLEAR and CH4 frames neither join nor break a set. It becomes a still
  when it has GREEN or ORANGE and BLUE or VIOLET, as a film colour group must.
- A **still** is composed with the colour film's pixel work (`colour`). The film
  places each channel through the alignment solve; these frames are not in it,
  so each channel is instead offset by its aim shift -- the change in Saturn's
  predicted position (`spice_geometry`) -- and the film's phase correlation
  refines that.
"""

from __future__ import annotations

import csv
import pickle
import shutil
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from voyager_flyby import colour, config, triage
from voyager_flyby.stages.repair_mask import camera_of, load_masks

COLOUR_FILTERS = set(colour.FILTERS)  # ORANGE, GREEN, BLUE, VIOLET
ABBR = {"ORANGE": "O", "GREEN": "G", "BLUE": "B", "VIOLET": "V"}
SOURCE_PX = 1000  # GEOMED frames are 1000 x 1000


@dataclass(frozen=True)
class Frame:
    product_id: str
    t: datetime
    camera: str  # "WA" / "NA"
    filter_name: str
    edit_mode: str | None
    saturn_row: float | None
    saturn_col: float | None


# --------------------------------------------------------------------------
# runs and sets
# --------------------------------------------------------------------------


def split_runs(frames: list[Frame], max_gap_s: float | None = None) -> list[list[Frame]]:
    """Time-ordered frames split wherever the camera changes or the gap is too long."""
    gap = config.DWELL_RUN_MAX_GAP_S if max_gap_s is None else max_gap_s
    runs: list[list[Frame]] = []
    for f in sorted(frames, key=lambda f: f.t):
        last = runs[-1][-1] if runs else None
        if last and f.camera == last.camera and (f.t - last.t).total_seconds() <= gap:
            runs[-1].append(f)
        else:
            runs.append([f])
    return runs


def aim_shift(a: Frame, b: Frame) -> float:
    """How far Saturn's predicted position moved between two frames (source px);
    inf when either has no pointing."""
    if None in (a.saturn_row, a.saturn_col, b.saturn_row, b.saturn_col):
        return float("inf")
    return float(np.hypot(b.saturn_row - a.saturn_row, b.saturn_col - a.saturn_col))


def colour_sets(run: list[Frame]) -> list[list[Frame]]:
    """The run's colour sets, in order: each a list of colour-filter frames
    (see the module docstring). Sets that cannot make a still are included;
    `is_still` tells them apart."""
    sets: list[list[Frame]] = []
    cur: list[Frame] = []
    for f in run:
        if f.filter_name not in COLOUR_FILTERS:
            continue
        if cur and (
            f.filter_name in {c.filter_name for c in cur}
            or (f.t - cur[0].t).total_seconds() > config.COLOUR_MAX_DT_S
            or aim_shift(cur[0], f) > config.DWELL_COLOUR_MAX_AIM_PX
        ):
            sets.append(cur)
            cur = []
        cur.append(f)
    if cur:
        sets.append(cur)
    return sets


def is_still(s: list[Frame]) -> bool:
    names = {f.filter_name for f in s}
    return bool(names & {"GREEN", "ORANGE"}) and bool(names & {"BLUE", "VIOLET"})


def filters_label(s: list[Frame]) -> str:
    return "".join(ABBR[f.filter_name] for f in s)


# --------------------------------------------------------------------------
# names (all sort chronologically)
# --------------------------------------------------------------------------


def run_dir_name(i: int, run: list[Frame]) -> str:
    a, b = run[0].t, run[-1].t
    span = (
        f"{a:%H%M}"
        if a == b
        else f"{a:%H%M}-{b:%H%M}"
        if a.date() == b.date()
        else f"{a:%H%M}-{b:%m%d_%H%M}"
    )
    n = len(run)
    return f"run_{i:02d}_{a:%Y-%m-%d}_{span}_{run[0].camera}_{n}frame{'s' if n > 1 else ''}"


def frame_file_name(j: int, f: Frame) -> str:
    return f"{j:02d}_{f.t:%H%M}_{f.filter_name}_{f.product_id.split('_')[0]}.png"


def still_file_name(k: int, s: list[Frame]) -> str:
    return f"colour_{k}_{s[0].t:%H%M}-{s[-1].t:%H%M}_{filters_label(s)}.png"


# --------------------------------------------------------------------------
# composing a still
# --------------------------------------------------------------------------


def compose_still(
    s: list[Frame], load: Callable[[str], np.ndarray], masks: dict[str, np.ndarray]
) -> tuple[np.ndarray | None, dict]:
    """(BGR uint8 still, record), or (None, record with `skipped`)."""
    by = {f.filter_name: f for f in s}
    record: dict = {"dropped": "", "skipped": ""}
    ref_name = "GREEN" if "GREEN" in by else "ORANGE"
    ref = by[ref_name]
    zoom = config.COLOUR_CANVAS_PX / SOURCE_PX
    centre = SOURCE_PX / 2

    def placement(f: Frame):
        return (
            zoom,
            0.0,
            centre + (f.saturn_row - ref.saturn_row),
            centre + (f.saturn_col - ref.saturn_col),
        )

    pl = {
        name: colour.place_source(load(f.product_id), f.edit_mode, *placement(f))
        for name, f in by.items()
    }
    valid = np.logical_and.reduce([m for _, m in pl.values()])
    subj, sky = colour.subject_and_sky(pl[ref_name][0], valid)
    spread = {name: colour.sky_spread(a, subj, sky) for name, (a, _) in pl.items()}
    ok = [v for v in spread.values() if np.isfinite(v)]
    limit = (
        max(config.COLOUR_SKY_SPREAD_MIN, config.COLOUR_SKY_SPREAD_FACTOR * np.median(ok))
        if ok
        else np.inf
    )
    dropped = [name for name, v in spread.items() if v > limit and name != ref_name]
    for name in dropped:
        del pl[name]
    record["dropped"] = " ".join(by[n].product_id for n in dropped)
    if not ({"BLUE", "VIOLET"} & set(pl)):
        record["skipped"] = "no usable blue channel"
        return None, record

    valid = np.logical_and.reduce([m for _, m in pl.values()])
    img = {name: a for name, (a, _) in pl.items()}
    placed_patch = {
        name: colour.place_mask(masks[camera_of(_instrument(by[name]))], *placement(by[name]))
        for name in img
    }
    patch = {name: m for name, (m, _) in placed_patch.items()}
    ok = {name: m for name, (_, m) in pl.items()}
    unaligned = []
    for name in [n for n in img if n != ref_name]:
        t, cc = align_ecc(img[ref_name], img[name], valid)
        if t is None:
            record[f"{name}_correction"] = f"refused (cc={cc:.3f})"
            unaligned.append(name)
            continue
        img[name] = translate(img[name], t)
        patch[name] = translate(patch[name], t)
        ok[name] = translate(ok[name].astype(np.float32), t, border=0.0) > 0.99
        record[f"{name}_correction"] = f"{t[0]:+.1f},{t[1]:+.1f} (cc={cc:.3f})"
    for name in unaligned:
        del img[name], patch[name]
    record["unaligned"] = " ".join(by[n].product_id for n in unaligned)
    if not ({"BLUE", "VIOLET"} & set(img)) or len(img) < 2:
        record["skipped"] = "too few channels could be aligned"
        return None, record
    valid = np.logical_and.reduce([ok[n] for n in img])
    if len(img) > 1:
        img = colour.refill(img, patch, placed_patch[ref_name][1])
    k = np.ones((colour.px(51), colour.px(51)), np.uint8)
    valid = cv2.erode(valid.astype(np.uint8), k).astype(bool)
    if valid.mean() < config.COLOUR_MIN_OVERLAP:
        record["skipped"] = "frames barely overlap"
        return None, record
    _, sky = colour.subject_and_sky(img[ref_name], valid)
    g_o, g_b = config.COLOUR_G_FROM_O_AND_B
    B = img["BLUE"] if "BLUE" in img else config.COLOUR_B_PER_V * img["VIOLET"]
    G = img["GREEN"] if "GREEN" in img else g_o * img["ORANGE"] + g_b * B
    R = img["ORANGE"] if "ORANGE" in img else G + config.COLOUR_R_FROM_G_MINUS_B * (G - B)
    record["channels"] = "".join(ABBR[n] for n in colour.FILTERS if n in img)
    rgb = colour.to_rgb(R, G, B, valid, sky, config.COLOUR_SATURATION)
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), record


def _unit(a: np.ndarray, valid: np.ndarray) -> np.ndarray:
    lo, hi = np.percentile(a[valid], [1, 99.5])
    return np.clip((a - lo) / (hi - lo + 1e-9), 0, 1).astype(np.float32)


def align_ecc(
    ref: np.ndarray, mov: np.ndarray, valid: np.ndarray
) -> tuple[np.ndarray | None, float]:
    """The translation (dx, dy) that `translate(mov, t)` needs to land on `ref`,
    by ECC (correlation coefficient, so a filter's different brightness does
    not matter) coarse to fine over 8x, 4x, 2x, 1x. Returns (None, cc) when ECC
    fails, the fit is weaker than `DWELL_COLOUR_MIN_ECC`, or the correction is
    larger than `DWELL_COLOUR_MAX_CORRECTION_PX` (canvas px at 1000)."""
    r, m = _unit(ref, valid), _unit(mov, valid)
    mask = cv2.erode(valid.astype(np.uint8), np.ones((colour.px(31), colour.px(31)), np.uint8))
    warp = np.eye(2, 3, dtype=np.float32)
    cc = float("nan")
    criteria = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 200, 1e-5)
    for f in (8, 4, 2, 1):
        rs = cv2.resize(r, None, fx=1 / f, fy=1 / f, interpolation=cv2.INTER_AREA)
        ms = cv2.resize(m, (rs.shape[1], rs.shape[0]), interpolation=cv2.INTER_AREA)
        ks = cv2.resize(mask, (rs.shape[1], rs.shape[0]), interpolation=cv2.INTER_NEAREST)
        w = warp.copy()
        w[:, 2] /= f
        try:
            cc, w = cv2.findTransformECC(rs, ms, w, cv2.MOTION_TRANSLATION, criteria, ks, 5)
        except cv2.error:
            return None, cc
        warp = w.copy()
        warp[:, 2] *= f
    t = warp[:, 2].astype(float)
    limit = config.DWELL_COLOUR_MAX_CORRECTION_PX * colour.scale()
    if cc < config.DWELL_COLOUR_MIN_ECC or np.hypot(*t) > limit:
        return None, cc
    return t, cc


def translate(a: np.ndarray, t: np.ndarray, border: float | None = None) -> np.ndarray:
    """`a` resampled so that out(x) = a(x + t): ECC's convention for a warp.
    Edges replicate, or take the constant `border`."""
    m = np.float32([[1, 0, t[0]], [0, 1, t[1]]])
    flags = (cv2.INTER_CUBIC if border is None else cv2.INTER_LINEAR) | cv2.WARP_INVERSE_MAP
    mode = cv2.BORDER_REPLICATE if border is None else cv2.BORDER_CONSTANT
    return cv2.warpAffine(
        a, m, a.shape[::-1], flags=flags, borderMode=mode, borderValue=border or 0.0
    )


def _instrument(f: Frame) -> str:
    return config.INSTRUMENT_WA if f.camera == "WA" else config.INSTRUMENT_NA


# --------------------------------------------------------------------------
# the task's work
# --------------------------------------------------------------------------


def load_frames(conn: sqlite3.Connection, product_ids: list[str]) -> list[Frame]:
    rows = conn.execute(
        f"""SELECT m.product_id, m.image_time, m.instrument_name, m.filter_name, m.edit_mode_id,
                   g.saturn_row, g.saturn_col
            FROM image_metadata m LEFT JOIN spice_geometry g USING (product_id)
            WHERE m.product_id IN ({",".join("?" * len(product_ids))})""",
        product_ids,
    ).fetchall()
    return [
        Frame(
            product_id=r[0],
            t=r[1] if isinstance(r[1], datetime) else datetime.fromisoformat(r[1]),
            camera="WA" if r[2] == config.INSTRUMENT_WA else "NA",
            filter_name=r[3],
            edit_mode=r[4],
            saturn_row=r[5],
            saturn_col=r[6],
        )
        for r in rows
    ]


def _clear_previous(out_dir: Path) -> None:
    """Remove only what an earlier run of this task wrote."""
    for d in out_dir.glob("run_*"):
        if d.is_dir():
            shutil.rmtree(d)
    (out_dir / "index.csv").unlink(missing_ok=True)


def write(
    conn: sqlite3.Connection, out_dir: Path, product_ids: list[str], chosen: set[str]
) -> dict:
    """Render every run into `out_dir`; `chosen` are the stills in the film now,
    labelled "selected" on their sheets as in `dwell-options`. Returns counts."""
    out_dir.mkdir(parents=True, exist_ok=True)
    _clear_previous(out_dir)
    masks = load_masks()

    def load(pid: str) -> np.ndarray:
        return pickle.loads((config.IMAGES_DIR / f"{pid}.pkl").read_bytes())

    frames = load_frames(conn, product_ids)
    runs = split_runs(frames)
    index: list[dict] = []
    counts = {"runs": len(runs), "frames": 0, "stills": 0, "sets_skipped": 0}
    for i, run in enumerate(runs, 1):
        d = out_dir / run_dir_name(i, run)
        d.mkdir()
        for j, f in enumerate(run, 1):
            a = load(f.product_id).astype(np.float32)
            meta = dict(
                conn.execute(
                    "SELECT image_time, instrument_name, filter_name, exposure_duration, "
                    "scan_mode_id, gain_mode_id, edit_mode_id "
                    "FROM image_metadata WHERE product_id=?",
                    (f.product_id,),
                ).fetchone()
            )
            label = "selected" if f.product_id in chosen else "unselected"
            sheet = triage.render_sheet(f.product_id, a, triage.frame_stats(a), meta, label)
            sheet.save(d / frame_file_name(j, f))
            counts["frames"] += 1
            index.append(_row(d, frame_file_name(j, f), "frame", [f]))
        k = 0
        for s in colour_sets(run):
            if not is_still(s):
                continue
            bgr, record = compose_still(s, load, masks)
            if bgr is None:
                counts["sets_skipped"] += 1
                index.append(_row(d, "", "colour_skipped", s, record))
                continue
            k += 1
            cv2.imwrite(str(d / still_file_name(k, s)), bgr)
            counts["stills"] += 1
            index.append(_row(d, still_file_name(k, s), "colour", s, record))
        print(f"[dwell-runs] {d.name}: {len(run)} frames, {k} colour")
    fields = sorted({key for r in index for key in r}, key=_field_order)
    with (out_dir / "index.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(index)
    return counts


_ORDER = [
    "run",
    "file",
    "kind",
    "t_start",
    "t_end",
    "filters",
    "product_ids",
    "channels",
    "dropped",
    "skipped",
]


def _field_order(k: str) -> tuple[int, str]:
    return (_ORDER.index(k) if k in _ORDER else len(_ORDER), k)


def _row(d: Path, file: str, kind: str, frames: list[Frame], record: dict | None = None) -> dict:
    return {
        "run": d.name,
        "file": file,
        "kind": kind,
        "t_start": f"{frames[0].t:%Y-%m-%d %H:%M:%S}",
        "t_end": f"{frames[-1].t:%Y-%m-%d %H:%M:%S}",
        "filters": " ".join(f.filter_name for f in frames),
        "product_ids": " ".join(f.product_id for f in frames),
        **(record or {}),
    }
