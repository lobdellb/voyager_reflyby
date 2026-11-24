"""The colour film (turn 42): colour frames, CLEAR gap frames and the dwell stills, in time order.

Untracked, like `export.run_export`, and with its conventions: it runs no
stage, refuses stale inputs (`export.input_problems` for the `colour` recipe,
which adds `repair_mask` to what the film's placement needs) unless
`allow_stale`, writes a fresh `output/export_colour_<stamp>/` per run, and
`resume` re-enters one. The pixel work is `colour`'s.

Four passes, because which CLEAR frames fill a gap depends on which colour
frames survived:

1. **colour frames** -> `frames/colour_<tag>.png` and a row per group in
   `groups.csv` (channels, rejections, shifts, or why it was skipped);
2. **CLEAR fill** from the surviving colour frames' times ->
   `frames/clear_<tag>.png`, `clear_frames.csv`;
3. **dwell stills** (`data/inputs/dwell_sequence.json`, greyscale, each with
   its own stretch) -> `frames/dwell_<product_id>.png`;
4. **sequence**: everything by time, the dwell section spliced in where the
   film's frames skip the dwell window, each still held its `hold_seconds` ->
   `images/image_NNNNN.png` and `frames.csv` (one row per output frame), then
   `video.mp4` at `EXPORT_FRAMERATE`.

`<tag>` is `YYYYmmdd_HHMMSS_<product_id>` of the frame's time (a colour frame's
is its reference channel's), which is also the sort order.
"""

from __future__ import annotations

import json
import pickle
import shutil
import sqlite3
import time
from datetime import UTC, datetime
from pathlib import Path

import cv2
import numpy as np
import pandas as pd

from voyager_flyby import colour, config, dwell, triage
from voyager_flyby.export import (
    STALE_BANNER,
    FrameManifest,
    StaleInputs,
    encode,
    input_problems,
    render_dwell_canvas,
)
from voyager_flyby.placement import FrameSequence
from voyager_flyby.stages.ingest import pickle_path
from voyager_flyby.stages.repair_mask import load_masks


def _metadata(conn: sqlite3.Connection) -> pd.DataFrame:
    cols = (
        "m.product_id, m.filter_name, m.instrument_name, m.image_time, "
        "m.edit_mode_id, m.exposure_duration, s.distance_km, s.speed_km_s"
    )
    m = pd.DataFrame(
        [
            dict(r)
            for r in conn.execute(
                f"SELECT {cols}, m.pvl_json FROM image_metadata m "
                "LEFT JOIN spice_geometry s ON s.product_id = m.product_id"
            )
        ]
    )
    m["scale"] = [json.loads(j)["IMAGE"]["REFLECTANCE_SCALING_FACTOR"] for j in m.pvl_json]
    m["t"] = pd.to_datetime(m.image_time, utc=True, format="ISO8601")
    return m.drop(columns="pvl_json")


def dwell_index(times: list[datetime]) -> int | None:
    """Where the dwell stills go in a time-ordered sequence: before its first
    frame at or after the dwell window's end. None unless the sequence has
    frames on both sides of the window (a narrowed render may not)."""
    start, end = config.DWELL_WINDOW_START, config.DWELL_WINDOW_END
    if not (any(t <= start for t in times) and any(t >= end for t in times)):
        return None
    return sum(t < end for t in times)


def decimate_range(items: list[tuple], start: datetime, end: datetime) -> list[tuple]:
    """Drop every other item (by position within the window) whose name's
    leading `%Y%m%d_%H%M%S` timestamp falls in `[start, end)` -- turn 43's fix
    for the slow, boring late-departure stretch. `items` are the (name, kind,
    path) tuples of the sequence pass, name-sorted; items outside the window
    pass through untouched, so the dwell splice point and frame numbering
    that follow see one shorter, still name-sorted list."""
    kept = []
    seen_in_range = 0
    for item in items:
        t = datetime.strptime(item[0][:15], "%Y%m%d_%H%M%S").replace(tzinfo=UTC)
        if start <= t < end:
            seen_in_range += 1
            if seen_in_range % 2 == 0:
                continue
        kept.append(item)
    return kept


def _append(path: Path, row: dict, columns: list[str]) -> None:
    frame = pd.DataFrame([row]).reindex(columns=columns)
    frame.to_csv(path, mode="a", header=not path.exists(), index=False)


def run_colour_export(
    conn: sqlite3.Connection | None = None,
    images_dir: Path | None = None,
    output_root: Path | None = None,
    mask_dir: Path | None = None,
    limit: int | None = None,
    since: str | None = None,
    until: str | None = None,
    resume: Path | str | None = None,
    allow_stale: bool = False,
    run_ffmpeg: bool = True,
    dwell_sequence: list[dwell.DwellEntry] | None = None,
) -> Path:
    """Render the colour film. Returns its run directory."""
    from voyager_flyby import db  # local import: connect() creates cache dirs

    conn = conn if conn is not None else db.connect()
    images_dir = Path(images_dir) if images_dir else config.IMAGES_DIR
    output_root = Path(output_root) if output_root else config.REPO_ROOT / "output"
    stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    out_dir = Path(resume) if resume else output_root / f"export_colour_{stamp}"
    if resume and not out_dir.is_dir():
        raise RuntimeError(f"cannot resume: {out_dir} does not exist")

    seq = FrameSequence.load(conn, limit=limit, since=since, until=until)
    problems = input_problems(conn, seq, ["colour"])
    if problems and not allow_stale:
        raise StaleInputs(problems)
    frames_dir = out_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    suffix = ""
    if problems:
        (out_dir / "stale.txt").write_text(
            "This render was made with --allow-stale. Its inputs had these problems:\n"
            + "".join(f"  {p}\n" for p in problems)
        )
        suffix = f"   {STALE_BANNER}"
        print(f"[export-colour] WARNING: rendering with {len(problems)} stale-input problem(s)")

    meta = _metadata(conn)
    edit_mode = dict(zip(meta.product_id, meta.edit_mode_id, strict=True))
    scale = dict(zip(meta.product_id, meta.scale, strict=True))
    telemetry = dict(
        zip(meta.product_id, zip(meta.distance_km, meta.speed_km_s, strict=True), strict=True)
    )
    film = set(seq)
    masks = load_masks(mask_dir)

    def place(pid):
        return colour.placed(seq, edit_mode, pid, images_dir)

    # 1. colour frames
    d = meta[meta.product_id.isin(film)].drop(columns="t")
    d = colour.frame_table(d.to_dict("records"))
    groups = colour.plan_groups(d)
    groups_csv = out_dir / "groups.csv"
    done = pd.read_csv(groups_csv) if groups_csv.exists() else pd.DataFrame(columns=["group"])
    seen = set(done.group)
    columns = ["group", "status", *colour.GROUP_COLUMNS]
    print(f"[export-colour] {len(groups)} colour groups, {len(seen)} already done", flush=True)
    started = time.monotonic()
    for k, g in enumerate(groups):
        key = colour.tag(colour.anchor_of(g))
        if key in seen:
            continue
        try:
            bgr, record = colour.compose_group(g, seq, place, masks, telemetry, note=suffix)
        except Exception as e:  # one odd group must not end a 35-minute run
            bgr, record = None, f"{type(e).__name__}: {e}"
        if bgr is None:
            print(f"[{k + 1}/{len(groups)}] {key}: skipped, {record}", flush=True)
            _append(groups_csv, {"group": key, "status": f"skipped: {record}"}, columns)
            continue
        anchor = record["anchor"]
        t = record["t"]
        cv2.imwrite(str(frames_dir / f"colour_{t:%Y%m%d_%H%M%S}_{anchor}.png"), bgr)
        row = {"group": key, "status": "ok", "film_index": seq.index(anchor), **record}
        _append(groups_csv, row, columns)
        if (k + 1) % 50 == 0:
            rate = (time.monotonic() - started) / (k + 1)
            print(f"[{k + 1}/{len(groups)}] {key} ({rate:.1f} s/group)", flush=True)

    # 2. CLEAR fill, from the colour frames that survived. Two groups can make the
    # same frame (one's reference channel swapped for the other's anchor); the
    # later write is the file, and the frame counts once.
    ok = pd.read_csv(groups_csv).query("status == 'ok'")
    col = pd.DataFrame(
        {
            "name": [
                f"{pd.Timestamp(t):%Y%m%d_%H%M%S}_{a}" for t, a in zip(ok.t, ok.anchor, strict=True)
            ],
            "anchor": ok.anchor.values,
        }
    ).drop_duplicates("name")
    col = col.sort_values("name")
    col["t"] = pd.to_datetime(col.name.str[:15], format="%Y%m%d_%H%M%S", utc=True)
    col = col.sort_values("t").reset_index(drop=True)
    plan = colour.plan_clear_fill(col, colour.clear_candidates(meta, film))
    print(f"[export-colour] {len(col)} colour frames; {len(plan)} CLEAR frames chosen", flush=True)

    def placed_with_masks(pid):
        img, valid = place(pid)
        subj, sky = colour.subject_and_sky(img, valid)
        black = float(np.median(img[sky])) if sky.mean() > 0.02 else 0.0
        return img - black, valid, subj, sky

    white_cache: dict[int, float] = {}

    def colour_white(i):
        """The white point colour frame i was drawn with, approximated by its
        reference channel's 99.7th percentile above black."""
        if i not in white_cache:
            lin, valid, _, _ = placed_with_masks(col.anchor[i])
            white_cache[i] = float(np.percentile(lin[valid], 99.7))
        return white_cache[i]

    clear_csv = out_dir / "clear_frames.csv"
    clear_columns = ["product_id", "t", "status", "spread", "clipped", "clip_dn", "white_dn", "gap"]
    for k, r in enumerate(plan.itertuples()):
        png = frames_dir / f"clear_{r.t:%Y%m%d_%H%M%S}_{r.product_id}.png"
        if png.exists():
            continue
        lin, valid, subj, sky = placed_with_masks(r.product_id)
        lin = lin * scale[r.product_id] / scale[col.anchor[r.before]]  # into the colour frames' DN
        spread = colour.sky_spread(lin, subj, sky) if subj.any() else np.inf
        if (
            valid.mean() < config.COLOUR_MIN_OVERLAP
            or not subj.any()
            or spread > config.CLEAR_FILL_MAX_SKY_SPREAD
        ):
            print(
                f"[clear {k + 1}/{len(plan)}] {r.product_id}: skipped (sky spread {spread:.3f})",
                flush=True,
            )
            _append(
                clear_csv,
                dict(product_id=r.product_id, t=r.t, status="skipped", spread=spread),
                clear_columns,
            )
            continue
        white = (1 - r.frac) * colour_white(r.before) + r.frac * colour_white(r.after)
        g, clipped, c = colour.clear_tone(lin, valid, subj, max(white, 0))
        if not clipped:  # nothing clipped: draw it the way a colour frame is drawn, to its own top
            g, _, c = colour.clear_tone(lin, valid, subj, float(np.percentile(lin[valid], 99.7)))
        bgr = cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)
        dist, speed = telemetry[r.product_id]
        colour.caption(
            bgr,
            f"{r.t:%Y-%m-%d %H:%M}   CLEAR (colour gap)   "
            f"{colour.telemetry_suffix(dist, speed)}{suffix}",
        )
        cv2.imwrite(str(png), bgr)
        row = dict(
            product_id=r.product_id,
            t=r.t,
            status="ok",
            spread=round(spread, 4),
            clipped=clipped,
            clip_dn=round(c),
            white_dn=round(white),
            gap=r.gap,
        )
        _append(clear_csv, row, clear_columns)

    # 3. dwell stills
    entries = dwell.load_sequence() if dwell_sequence is None else dwell_sequence
    bad = dwell.validate(entries, set(triage.dwell_ids()))
    if bad:
        raise RuntimeError("dwell sequence is invalid:\n  " + "\n  ".join(bad))
    times = dict(zip(meta.product_id, meta.t, strict=True))
    entries = dwell.sort_chronologically(entries, times)
    for e in entries:
        png = frames_dir / f"dwell_{e.product_id}.png"
        if png.exists():
            continue
        with open(pickle_path(images_dir, e.product_id), "rb") as f:
            still = render_dwell_canvas(pickle.load(f), e.stretch, e.zoom)
        size = (config.COLOUR_CANVAS_PX, config.COLOUR_CANVAS_PX)
        bgr = cv2.cvtColor(
            cv2.resize(still, size, interpolation=cv2.INTER_AREA), cv2.COLOR_GRAY2BGR
        )
        dist, speed = telemetry[e.product_id]
        colour.caption(
            bgr,
            f"{times[e.product_id]:%Y-%m-%d %H:%M}   dwell still   "
            f"{colour.telemetry_suffix(dist, speed)}{suffix}",
        )
        cv2.imwrite(str(png), bgr)

    # 4. the sequence: this run's colour frames and planned CLEAR frames that rendered
    meta_by = meta.set_index("product_id")
    names = [("colour", n) for n in col.name]
    names += [
        ("clear", f"{t:%Y%m%d_%H%M%S}_{pid}")
        for t, pid in zip(plan.t, plan.product_id, strict=True)
    ]
    items = sorted(
        (name, kind, frames_dir / f"{kind}_{name}.png")
        for kind, name in names
        if (frames_dir / f"{kind}_{name}.png").exists()
    )
    items = decimate_range(items, config.COLOUR_DECIMATE_START, config.COLOUR_DECIMATE_END)
    ts = [datetime.strptime(name[:15], "%Y%m%d_%H%M%S").replace(tzinfo=UTC) for name, _, _ in items]
    at = dwell_index(ts)
    if entries and at is None:
        print(
            "[export-colour] WARNING: this frame list does not straddle the dwell window; no stills"
        )
    images = out_dir / "images"
    if images.exists():
        shutil.rmtree(images)  # numbering is positional: a resumed run renumbers
    images.mkdir()
    manifest = FrameManifest(out_dir / "frames.csv")
    n = 0

    def emit(src: Path, pid: str, kind: str, stretch: str = "pipeline", hold: int = 0):
        nonlocal n
        shutil.copyfile(src, images / f"image_{n:05d}.png")
        r = meta_by.loc[pid]
        manifest.write(
            frame=n,
            product_id=pid,
            image_time=r.t.to_pydatetime(),
            instrument=r.instrument_name,
            filter_name=r.filter_name,
            kind=kind,
            centering="identity" if kind == "dwell" else "",
            stretch=stretch,
            hold_index=hold,
        )
        n += 1

    for i, (name, kind, p) in enumerate(items):
        if i == at:
            for e in entries:
                for h in range(e.frame_count(config.EXPORT_FRAMERATE)):
                    emit(
                        frames_dir / f"dwell_{e.product_id}.png",
                        e.product_id,
                        "dwell",
                        e.stretch,
                        h,
                    )
        emit(p, name.split("_", 2)[2], kind)
    counts = {k: sum(1 for _, kind, _ in items if kind == k) for k in ("colour", "clear")}
    print(
        f"[export-colour] {n} frames: {counts['colour']} colour, {counts['clear']} CLEAR, "
        f"{n - len(items)} dwell ({len(entries) if at is not None else 0} stills)"
        f" = {n / config.EXPORT_FRAMERATE:.0f} s at {config.EXPORT_FRAMERATE} fps",
        flush=True,
    )
    if run_ffmpeg:
        encode(images, out_dir / "video.mp4")
    return out_dir
