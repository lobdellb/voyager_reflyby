# Turn 24 — plan

Builds the six-pane, time-aligned filter-brightness comparison video from
`brief.md` §2 (as resolved by §3's answers): a standalone diagnostic, not a
pipeline stage, reusing `export`'s placement/rescale code and rendered the
same way `saturn_stabilized` renders today. No numbers/ROI extraction (Q1,
Q6), no staleness cutoff (Q3), the six export filters only (Q5).


## 1. New module — `src/voyager_flyby/filter_compare.py`

Pure orchestration: DB reads, existing `export`/PIL calls, no new image math.
Docstring states up front what it is not: not a pipeline stage, writes no
tables, doesn't touch `register`/`export`/`normalize`.

### 1.1 Candidate frames per filter

```python
def candidate_frames(conn: sqlite3.Connection, filter_name: str) -> list[sqlite3.Row]:
    """Every is_used frame of one filter with enough to place and stretch it.

    Ordered by image_time -- the order nearest() below assumes. Mirrors
    export.select_frames' column set and its register-correction join, minus
    every selection rule (camera, dwell window, date range, excluded
    filters): this tool wants the nearest frame of a given filter regardless
    of which camera the real film would have picked at that instant.
    """
    tables = {r["name"] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    )}
    centre = "s.center_row, s.center_col"
    joins = ""
    if "register" in tables:
        joins = " LEFT JOIN register r USING (product_id)"
        centre = (
            "s.center_row + COALESCE(r.drow, 0.0) AS center_row, "
            "s.center_col + COALESCE(r.dcol, 0.0) AS center_col"
        )
    return conn.execute(
        f"""
        SELECT m.product_id, m.image_time, m.filter_name, h.p01, h.p99,
               s.zoom, s.rotation_deg, s.centering, {centre}
        FROM image_metadata m
        JOIN histogram_norm h USING (product_id)
        LEFT JOIN saturn_centered_scaled s USING (product_id){joins}
        WHERE m.is_used = 1 AND m.filter_name = ?
        ORDER BY m.image_time ASC
        """,
        (filter_name,),
    ).fetchall()
```

`histogram_norm` is an inner join here (unlike `select_frames`'s deliberate
left join): this tool requires `normalize` to have already run (declared
dependency below), so a missing row is a real gap worth a loud `KeyError`-ish
failure rather than a silently thinner candidate list. `saturn_centered_scaled`
stays a left join with a placement fallback (§1.3) because a handful of
`is_used` frames can legitimately lack it (no trusted pointing at all).

### 1.2 Mission instants and nearest-frame lookup

```python
def mission_instants(
    conn: sqlite3.Connection, filters: Sequence[str], step_hours: float
) -> list[datetime]:
    """A fixed-interval spread of instants from the first to the last used
    frame of any of `filters`, step_hours apart."""
    lo, hi = conn.execute(
        "SELECT MIN(image_time), MAX(image_time) FROM image_metadata "
        f"WHERE is_used = 1 AND filter_name IN ({','.join('?' * len(filters))})",
        filters,
    ).fetchone()
    step = timedelta(hours=step_hours)
    out, t = [], lo
    while t <= hi:
        out.append(t)
        t += step
    return out


def nearest(rows: list[sqlite3.Row], times: list[datetime], instant: datetime) -> sqlite3.Row | None:
    """The candidate whose image_time is closest to instant. No staleness cap
    (brief.md Q3) -- this always returns the nearest frame that exists, no
    matter how far away in time."""
    if not rows:
        return None
    i = bisect.bisect_left(times, instant)
    if i == 0:
        return rows[0]
    if i == len(rows):
        return rows[-1]
    before, after = rows[i - 1], rows[i]
    return before if (instant - before["image_time"]) <= (after["image_time"] - instant) else after
```

`times` is `[r["image_time"] for r in rows]`, built once per filter by the
caller and passed in so `run()` doesn't re-derive it every instant.

### 1.3 Placement and pane rendering

```python
def _placement(row: sqlite3.Row) -> export.Placement:
    """saturn_stabilized if the frame has one, else export's own
    source-centered fallback -- same rule export.py applies when a recipe
    returns None, so a pane never goes blank for a frame that simply lacks
    trusted pointing."""
    if row["zoom"] is not None and row["center_row"] is not None:
        return export.Placement(
            float(row["zoom"]), float(row["rotation_deg"] or 0.0),
            row["center_row"], row["center_col"],
        )
    return export._place_basic(row)


def render_pane(image: np.ndarray, row: sqlite3.Row, pane_px: int) -> Image.Image:
    """One frame, placed and stretched exactly as saturn_stabilized renders
    it today (brief.md Q4) -- just at pane resolution, not the full 2000px
    export canvas."""
    p = _placement(row)
    v = export.place_on_canvas(
        image, p.zoom, p.rotation_deg, p.center_row, p.center_col,
        canvas=pane_px, fill=row["p01"] or 0.0,
    )
    return Image.fromarray(export.rescale(v, row["p01"], row["p99"]), "L").convert("RGB")
```

`export._place_basic` is currently private (leading underscore); make it
non-private (`place_basic`) as part of this change, since a second module now
calls it legitimately. Trivial rename, no behaviour change; update
`export.py`'s own `RECIPES` dict and any internal call sites together so
nothing is left calling a name that no longer exists.

### 1.4 Grid composition

```python
GRID = [  # (row, col) -- fixed position per filter for the whole run
    ("VIOLET", 0, 0), ("BLUE", 0, 1), ("GREEN", 0, 2),
    ("CLEAR", 1, 0), ("ORANGE", 1, 1), ("UV", 1, 2),
]
CAPTION_PX = 28
HEADER_PX = 32

def compose_grid(
    panes: dict[str, tuple[Image.Image, sqlite3.Row | None]], pane_px: int, instant: datetime
) -> Image.Image:
    """2 rows x 3 cols, filter fixed to the same slot every frame, each pane
    captioned with its filter and the actual source timestamp (brief.md
    §2's "still worth captioning... so a viewer can see when each pane is
    actually from")."""
    w, h = pane_px * 3, HEADER_PX + (pane_px + CAPTION_PX) * 2
    sheet = Image.new("RGB", (w, h), "#181818")
    d = ImageDraw.Draw(sheet)
    d.text((8, 6), f"nominal instant: {instant.isoformat()}", fill="#ffe")
    for name, gr, gc in GRID:
        x, y = gc * pane_px, HEADER_PX + gr * (pane_px + CAPTION_PX)
        img, row = panes[name]
        sheet.paste(img, (x, y))
        if row is None:
            d.text((x + 6, y + pane_px + 4), f"{name}: no frame", fill="#f66")
        else:
            stale = "" if row["centering"] == "saturn" else f"  ({row['centering']})"
            d.text(
                (x + 6, y + pane_px + 4),
                f"{name}  {row['image_time'].isoformat(sep=' ', timespec='minutes')}{stale}",
                fill="#ffe",
            )
    return sheet
```

A `row is None` pane (a filter with literally zero `is_used` frames, which
does not happen for the six export filters today but costs nothing to guard)
is rendered as a flat panel with its slot's caption, not skipped -- the grid
position must stay fixed and identifiable across the whole video.

### 1.5 Orchestration

```python
def run(
    conn: sqlite3.Connection,
    out_dir: Path,
    step_hours: float | None = None,
    pane_px: int | None = None,
    limit: int | None = None,
) -> Path:
    step_hours = step_hours if step_hours is not None else config.FILTER_COMPARE_STEP_HOURS
    pane_px = pane_px if pane_px is not None else config.FILTER_COMPARE_PANE_PX
    filters = config.FILTER_COMPARE_FILTERS

    per_filter = {f: candidate_frames(conn, f) for f in filters}
    times = {f: [r["image_time"] for r in rows] for f, rows in per_filter.items()}
    instants = mission_instants(conn, filters, step_hours)
    if limit:
        instants = instants[:limit]

    images_dir = out_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)
    cache: dict[str, np.ndarray] = {}  # product_id -> array, evicted per instant

    for n, instant in enumerate(instants, 1):
        panes = {}
        cache.clear()
        for f in filters:
            row = nearest(per_filter[f], times[f], instant)
            if row is None:
                panes[f] = (Image.new("RGB", (pane_px, pane_px), "#000"), None)
                continue
            pkl = config.IMAGES_DIR / f"{row['product_id']}.pkl"
            image = pickle.loads(pkl.read_bytes()).astype(np.float32)
            panes[f] = (render_pane(image, row, pane_px), row)
        sheet = compose_grid(panes, pane_px, instant)
        sheet.save(images_dir / f"frame_{n:05d}.png")
        if n % 25 == 0 or n == len(instants):
            print(f"[filter-compare] {n}/{len(instants)}")

    exe = export.ffmpeg_exe()
    video = out_dir / "video.mp4"
    cmd = [
        exe, "-y", "-framerate", str(config.FILTER_COMPARE_FRAMERATE),
        "-i", str(images_dir / "frame_%05d.png"),
        *config.EXPORT_FFMPEG_ARGS, str(video),
    ]
    subprocess.run(cmd, check=True)
    print(f"[filter-compare] {len(instants)} instants -> {video}")
    return out_dir
```

One pickle load per filter per instant (not per grid position -- the two are
the same thing here since each filter has exactly one slot), no caching
across instants: a frame can be the nearest match for several consecutive
instants when a filter's cadence is coarser than `step_hours`, and re-reading
its ~4MB pickle each time is cheap next to the alternative of an unbounded
whole-run cache. Cost is unmeasured; report actual wall time in §5 rather
than estimate it here.


## 2. Config — `src/voyager_flyby/config.py`

New section, after the `Frame-to-frame registration` section:

```python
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
```

## 3. Task — `tasks.py`

Follows the `bad-image-triage`/`dwell-options` shape: force the declared
dependencies, default `output/filter_compare`, no destructive DB write.

```python
@task(name="filter-compare")
def filter_compare(c, out=None, step_hours=None, pane_px=None, limit=None):
    """Six-pane, time-aligned video comparing filter brightness (turn 24).

    One grid frame per mission instant (coarse, whole-mission spread by
    default), each pane the nearest is_used frame of that filter, placed and
    stretched exactly as saturn_stabilized renders today. Diagnostic only --
    writes output/filter_compare/{images,video.mp4}, no DB writes, no
    pipeline integration. --limit renders only the first N instants, for a
    quick look before committing to a full run.

    Depends on normalize (histogram_norm) and saturn_centered_scaled
    (placement); both are forced to run. register is used opportunistically
    if its table already exists, but is not forced -- most candidate frames
    for this tool fall outside export.select_frames's set, which is the only
    set register covers (DRIFT.md finding 2).
    """
    from pathlib import Path

    from voyager_flyby import config, filter_compare as fc

    _run_stage("normalize")
    _run_stage("saturn_centered_scaled")
    out_dir = Path(out) if out else config.REPO_ROOT / "output/filter_compare"
    fc.run(
        _connect(),
        out_dir,
        step_hours=float(step_hours) if step_hours is not None else None,
        pane_px=int(pane_px) if pane_px is not None else None,
        limit=int(limit) if limit is not None else None,
    )
```


## 4. Tests — `tests/test_filter_compare.py`

Per `CLAUDE.md`: test the actual rendered pixels the tool claims to produce,
not only the SQL/matching logic around them.

- `test_nearest_picks_the_closer_of_two_bracketing_times` — three synthetic
  rows either side of an instant; confirm ties break toward the earlier row
  (documents the `<=` in `nearest`, doesn't leave it accidental) and confirm
  before-range / after-range instants clamp to the first/last row rather than
  raising.
- `test_nearest_returns_none_for_an_empty_filter` — guards the `panes[f] =
  (blank, None)` path in `run()`.
- `test_nearest_has_no_staleness_cutoff` — a row a full year from the
  instant is still returned in preference to no row at all (the Q3 decision,
  asserted so a future staleness cutoff can't be reintroduced silently).
- `test_placement_falls_back_to_source_centered` — a row with `zoom=None`;
  assert `_placement` returns the same `(1.0, 0.0, 499.5, 499.5)` `export`'s
  own fallback would.
- `test_render_pane_matches_saturn_stabilized_pixel_for_pixel` — build a
  synthetic frame and a row with concrete `zoom/rotation_deg/center_row/
  center_col/p01/p99`; assert `render_pane`'s output array equals
  `export.rescale(export.place_on_canvas(...), p01, p99)` called directly
  with the same arguments. This is the "test the path, not just the data"
  check: it fails if `render_pane` ever drifts from calling the real export
  path (e.g. someone "simplifies" it into a hand-rolled resize).
- `test_compose_grid_places_each_filter_in_its_fixed_slot` — six distinct
  solid-colour panes (one per filter, each a different constant value);
  assert the composed sheet's pixel value at each `GRID` slot's centre
  matches that filter's colour, not adjacent slots' -- catches a transposed
  `(row, col)` before it ships silently, which a size-only assertion would
  not.
- `test_compose_grid_labels_a_missing_frame_instead_of_hiding_it` — one
  filter's `(img, row)` is `(blank, None)`; assert its caption reads
  `"{filter}: no frame"` rather than an ordinary timestamp caption.

No test drives `run()`'s ffmpeg call or the real DB/cache -- `subprocess.run`
against `ffmpeg_exe()` is already exercised by `test_export.py`'s equivalent
path, and re-testing it here would be redundant with no new risk covered.


## 5. Documentation

- **`SPEC.md`**:
  - Add `inv filter-compare [--step-hours H] [--pane-px N] [--limit N]
    [--out DIR]` to the invoke-task inventory, next to the other diagnostic
    tasks (`bad-image-triage`, `dwell-options`, etc.).
  - Update the "There is no per-filter render flag" paragraph (§ Export &
    compilation) to distinguish turn 10's removed single-filter videos from
    this tool: still no per-filter *export* flag, but a separate
    time-aligned six-pane comparison video now exists as a diagnostic
    (`inv filter-compare`), built for a different purpose (looking at
    cross-filter brightness, not watching motion) and not part of `export`.
- **`KNOWN_ISSUES.md`**: new entry recording the Q4 compromise so it isn't
  quietly invisible six months from now --

  > **KI-37 — The filter-comparison video reuses per-image normalization,
  > which can mask the brightness differences it exists to show**
  > Category: Compromise. Status: Open, by design (turn 24).
  > `inv filter-compare` stretches every pane by its own frame's `(p01, p99)`
  > from `histogram_norm`, matching how every other render in this project
  > displays images (brief.md Q4, explicit user call over a global/raw-DN
  > alternative). A per-image percentile stretch normalizes away much of the
  > absolute brightness difference between filters -- exactly the signal
  > `SPEC.md` future-work item 6 ("Reconcile the spectral filters") wants
  > measured. What survives the stretch is still informative (contrast,
  > relative disk/ring/sky balance, artifacts), just not an absolute-DN
  > comparison. Closes if/when item 6's actual measurement work happens and
  > needs raw or globally-stretched panes instead.


## 6. Run

1. Implement §1–§4, tests green, `inv lint` clean.
2. `inv filter-compare --limit 10` first -- a fast sanity pass (ten grid
   frames, seconds not minutes) to catch a wrong slot mapping, a caption
   crash, or an `ffmpeg` environment issue (per `CLAUDE.md`'s ffmpeg trap)
   before committing to the full run.
3. `inv filter-compare` for the full mission spread. Report actual instant
   count, wall time, and output size plainly -- no time estimate above is a
   promise.
4. Confirm `output/filter_compare/video.mp4` plays and each pane's caption
   matches its visible content (spot check a handful of frames by eye) before
   calling this done.


## 7. Not in scope

- Any brightness/statistics extraction (Q6) -- parked for a possible later
  turn, not stubbed out here.
- Any change to `export.py` behavior beyond the `_place_basic` ->
  `place_basic` rename (§1.3), which changes no output.
- Updating `KNOWN_ISSUES.md`'s `KI-7`/`KI-36` limb-fit narration -- `SPEC.md`
  was the only correction asked for (brief.md Q7); already done as its own
  edit, ahead of this plan.
- Reconciling filter brightness in the real export/film (`SPEC.md`
  future-work item 6) -- this tool is the look, not the fix.
