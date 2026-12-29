# Reference: the films

How the two renders are made: the greyscale export with its recipes, the dwell
section both films share, the colour film, and the colour stills. Neither render
is a pipeline stage: each reads the stage tables, refuses to render when they
are stale, and writes a new folder under `output/`. How to run them is in
`docs/operating.md`; how long they take is in `docs/building-the-film.md`.

## The greyscale export (`inv export`)

**`inv export [--name RECIPE] [--no-annotate] [--triage] [--compare] [--limit N]
[--since D] [--until D] [--resume DIR] [--allow-stale] [--db PATH] [--no-overlay]`**

Not tracked in the DB. Overwrite-safe by output-path timestamping. Runs no stage
and dirties nothing; `--db PATH` reads another database (e.g. a scratch copy).

**Placement comes from the geometry model.** `run_export` loads
`FrameSequence.load(conn, limit, since, until)` once and renders each frame from
`seq.row(pid, upto="override")` — base, rotation fix, ORB position and the hand
override composed by `placement.compose` (`docs/code-structure.md`, *Geometry
model*). There is no SQL fold
and no separate override merge in the export.

**Stale or incomplete inputs stop the render before anything is written** —
before the run directory exists, so a refused export leaves nothing behind.
`export.input_problems(conn, seq, recipes)` calls `pipeline.freshness`
(read-only) for the stages the chosen recipes consume, `export.RECIPE_STAGES`:

| recipe | stages checked |
|---|---|
| `basic` | `normalize` |
| `saturn_centered` | `normalize`, `spice` |
| `saturn_centered_scaled` | `normalize`, `saturn_centered_scaled`, and the six ORB stages (`export.ALIGN_STAGES`) |
| `saturn_stabilized` | the same |

A config change is reported whole; stale stamps and pending work are counted only
over **this render's frames**, so `--limit`/`--since` judge only what they show.
For the two geometry recipes every frame must also have a base, a `rotation_fix`
and an `orb_solve` row. A pin saved since `orb_solve` last ran makes it pending,
so the export refuses until `inv orb-solve`. Any problem raises `StaleInputs`; `inv export` prints the list and exits 1.
**`--allow-stale`** renders anyway: it writes the list to `<run_dir>/stale.txt`,
prints it, and burns `STALE INPUTS: see stale.txt` into every frame's caption,
forcing annotation on (as `--triage` does).

**Every run writes `<run_dir>/override_review.txt`** — `product_id<TAB>reason`
per entry of `FrameSequence.override_review()`, empty when there are none — and
prints how many frames in this render carry a hand-corrected pin.

**`--resume DIR`** re-enters an existing run directory and renders only the
frames whose PNGs are missing, then encodes. It is a *restart, not a
checkpoint*: the frame list is recomputed and every `frames.csv` row rewritten,
so a resumed run and an uninterrupted one produce the same directory. If the
database has moved in between, delete the directory rather than resuming into it
— frame numbering is positional, so a changed `is_used` set would silently
mis-map old frames to new products.

It exists because a full render takes a long time and the machine this was
built on cannot reliably hold a process open that long; without it every
interruption restarts from zero, so a long render might never finish. The rest of
the export stays deliberately unresumable — this skips work, it does not track
it.

Recipes differ in **one thing only** — where the source frame is pasted on the
canvas. Frame selection, ordering, the camera-by-date filter, brightness
rescale, annotation and encoding are shared, which is what makes comparing two
recipes meaningful.

| Recipe | Placement | `Transform` fields used |
|---|---|---|
| `basic` | source-centered; every frame lands at the same canvas coordinates | none |
| `saturn_centered` | pasted so the SPICE-predicted Saturn centre lands at the canvas centre: offset `(canvas/2 − saturn_row, canvas/2 − saturn_col)`, rounded to int | none (reads `spice_geometry` directly) |
| `saturn_centered_scaled` | the composed centre at the canvas centre, **and** resampled by the composed `zoom` so apparent size is continuous across the camera transitions. Inside a degraded-pointing window it selects wide angle and places source-centred | `zoom`, `center_row/col`; ignores `rotation_deg` |
| `saturn_stabilized` | as above, **and** rotated by the composed `rotation_deg`, which holds Saturn's pole at its leg's constant target angle (47.5° inbound, 248.5° outbound) so the tilt is fixed and the wobble is gone | all four |

`saturn_centered` **clips at the canvas edges**. Large shifts near closest
approach push the source partly or wholly off-canvas (~3.9% of frames); the
overlap is pasted and the rest discarded. Under the scaled and stabilized
recipes clipping is the normal case rather than the exception — an August 2026
stabilized render reported 2,817 of 9,186 (31%) — because a magnified source is
larger than the canvas by construction; that is the zoom working, not a fault.
A source entirely off-canvas yields a black frame rather than an error, so frame
numbering stays gapless for ffmpeg — nothing is ever silently dropped. A frame
with no `spice_geometry` row, or with `has_pointing = 0`, falls back to
source-centered placement and is counted in the run summary.

Centring relocates the jitter from Saturn to the frame borders: the source
slides within the canvas, so the black edges move. That is intended, not a
defect.

**Frames carry a burned-in `frame/time/pid` caption by default** — annotation is
ON unless `--no-annotate` is passed. It is an opt-out rather than an opt-in
because every frame anyone reviews needs to be identifiable (by frame
number, timestamp, and product id) without a second lookup against `frames.csv`,
and losing that has cost investigation time more than once. **Frames are
written grayscale** (`mode="L"`) only with `--no-annotate`, which roughly halves
both runtime and disk against RGB and matches the source data; annotating (the
default) or `--triage` promotes to RGB, because the overlay colours are not
grey.

**`--triage` is a second, purpose-built annotation style** for scrubbing a
rendered video to find problem frames rather than reading a paused one: bigger
text (`TRIAGE_ANNOTATE_FONT_SIZE` vs `ANNOTATE_FONT_SIZE`) on a solid background
box (`TRIAGE_ANNOTATE_BG_COLOR`), so it stays legible against whatever the frame
holds. It implies annotation even with `--no-annotate`, and always wins if both
are given. It draws the same three lines as the default annotation
(frame/time/product_id), then (when `orb_solve` exists) `links N` — the
frame's good ORB links — with `pinned` on a pinned frame, and a red `REVIEW:
<kind>` line when the pinning review lists it, plus a red (`TRIAGE_FLAG_COLOR`) `FALLBACK` line when
that recipe's placement fell back to source-centred and/or a `CLIPPED` line
when the source ran past the canvas edge — the two failure modes the render
loop already computes per frame, surfaced on the frame itself. The intended
loop: watch the video, note a problem frame's number and `product_id`, then
resolve what happened via that run's `frames.csv` and the annotation tool.

**Scaling is applied after centring.** Because Saturn sits at the canvas centre
it is the fixed point of the scaling, so scaling the centred canvas and scaling
the source then pasting at a corrected offset are algebraically identical. The
renderer does the latter, and crops to the visible window first — only
`canvas / zoom` source pixels can ever appear, which is ~150× fewer pixels at
maximum zoom. The crop carries a filter margin that is deliberately *not*
trimmed: pasted at the returned offset it falls outside the canvas, keeping the
resampling artifacts off-screen.

Placement is **two resampling steps, deliberately**: a Lanczos `resize` for the
scale, then an affine rotation at 1:1. A single affine would be nicer, but PIL's
`transform` offers only NEAREST/BILINEAR/BICUBIC and samples pointwise — using it
to *reduce* (regime A runs at zoom 0.66) would alias, because unlike `resize` it
does not widen the filter support. Rotating at 1:1 cannot alias. When
`rotation_deg == 0` the second step is skipped, so the unrotated recipes are
byte-identical.

Resampling is **Lanczos on float32, before the percentile rescale** — it models
a linear-radiance process, while the rescale clips, so clipping before averaging
would be wrong. One quantization, at the end. `SCALE_RESAMPLE_FILTER` falls back
to `BICUBIC` if limb ringing is objectionable.

**The canvas the source does not cover is filled with `p01`, not zero.** On the
zoomed and rotated paths the canvas is still float32 and un-rescaled when the
source is pasted into it, so the fill has to be the value that *rescales* to
black. Zero does not: `p01` is negative on 89% of the frames, so a zero fill
renders as a grey whose level varies frame to frame — a flicker across ~85% of
every approach and departure frame, which once shipped in a whole render.
The unzoomed path pastes an already-`uint8` frame, where the canvas's own zero
is black, and passes no fill. That two-path split is the underlying fault; the
fill is the correction, not the cure.

`--compare` renders `basic` and `saturn_centered` over one identical frame list,
loading each source pickle once (~40% faster than two runs, and structurally
unable to desynchronize the two videos). `--limit N` truncates the frame list
for a quick look, as do `--since` / `--until` (`YYYY-MM-DD`). Neither reshapes a
pipeline, so both are consistent with the intent of the *named recipes only*
rule: a new export **shape** still means a new named recipe.

They do, however, change whether the dwell section belongs in the render at all.
The section is spliced only into a frame list that **straddles** the dwell
window — at least one frame at or before its start and one at or after its end.
A narrowed list that falls entirely on one side gets no dwell section, and the
run says so. Without this rule, `--limit 300` would silently omit the section (while
still announcing it) and `--since 1980-11-20` would splice the closest-approach
stills onto the front of a departure-only clip.

As of December 2026 the frame list is **8,774 sources** which, with the dwell section's 720
held frames spliced in (18 stills of 4 s at 10 fps), becomes **9,494 output
frames — 15:49 at 10 fps**.

The run prints a rate and ETA every 200 frames and a summary of elapsed time,
fallbacks, clipped frames and output size. Rotation is a second resampling pass
over the whole canvas, so `saturn_stabilized` is the slowest recipe. A full
stabilized render is several GB of PNGs.

ffmpeg is resolved from `PATH`, falling back to a pip-provided static build
(`imageio_ffmpeg`) when present. If neither exists the render still completes
and the PNGs are kept — only the encode step fails.

```
output/export_{recipe}_{yyyyMMdd_hhmmss}/
├── images/
│   ├── image_00000.png
│   └── ...
├── overlay/              # unless --no-overlay
│   ├── overlay_00001.jpg # numbered like the image it goes with
│   └── ...
├── frames.csv
├── override_review.txt   # every run; empty when nothing needs review
├── stale.txt             # only with --allow-stale and a problem to report
└── video.mp4

output/export_compare_{yyyyMMdd_hhmmss}/       # --compare
├── images_basic/
├── images_saturn_centered/
├── overlay_basic/
├── overlay_saturn_centered/
├── frames.csv
├── video_basic.mp4
└── video_saturn_centered.mp4
```

**`frames.csv` is the run's own index**, one row per *output* frame:

```
frame,product_id,image_time,instrument,filter_name,kind,centering,stretch,hold_index
```

`kind` is `video` or `dwell`; `stretch` is `pipeline` for video frames and, for
a held grey still, its tuning's slug (`tone.slug`: `default` when untuned, else
`<curve>-<8 hex>`, a hash of the settings) — `colour` for a colour still in the
colour film; `hold_index` counts output frames within a hold, so each of the
40 identical PNGs of one dwell still (4 s at 10 fps) resolves on its own. A
colour still's rows name its reference channel as `product_id`.
It exists because a frame number stops resolving the moment the database moves
on — `is_used` changes and the mapping from index to `product_id` is void — so a
render has to carry its own index rather than have one reconstructed later. One
file per run, not per recipe: numbering is identical across the recipes in a
`--compare` run, which is what makes comparing them honest. Rows are flushed as
frames are written, so a run that dies part-way still leaves a usable record.

`{yyyyMMdd_hhmmss}` is the wall-clock UTC instant `inv export` was invoked.
Frame numbers are zero-padded to 5 digits, starting at `00000`.

**Shared by every recipe** (steps 1–4 are `placement.select_rows`, the frame list
`FrameSequence` is built from):

1. Query `image_metadata LEFT JOIN histogram_norm USING (product_id)` where
   `is_used = 1`. Every join is a LEFT join, so a missing row never silently
   drops a frame. A frame that survives every selection rule below but has no
   `histogram_norm` row **fails the run**, naming the count and the first few
   product ids — an inner join there meant an interrupted `inv normalize` would
   quietly shorten the film instead. The check runs after the
   selection rules, so an unnormalized frame the camera or filter rule drops
   anyway cannot block the export.
2. Filter camera-by-date:
    - If `CAMERA_SWITCH_START <= image_time < CAMERA_SWITCH_END`: keep rows where
      `instrument_name = INSTRUMENT_WA`.
    - Otherwise: keep rows where `instrument_name = INSTRUMENT_NA`.
    - Any row whose `instrument_name` is neither: log a warning and skip.
3. Filter by spectral filter: drop any row whose `filter_name` is in
   `EXPORT_EXCLUDED_FILTERS = ("SODIUM", "CH4_U", "CH4_JS")`. A NULL
   `filter_name` is **kept** — unknown must not mean excluded.
4. Order by `(image_time ASC, product_id ASC)`.
5. Every surviving `filter_name` passes through untouched and they are
   interleaved in time, so expect visible brightness/colour flicker: 1,641 BLUE,
   1,607 VIOLET, 1,587 GREEN, 1,548 CLEAR, 1,253 ORANGE, 1,138 UV.
6. For each surviving row (index `i` starting at 0):
    - Load pickle → `image` (float32, 1000×1000). Loaded **once**, then reused by
      every recipe in the run.
    - Rescale: `v = np.clip((image - p01) / (p99 - p01), 0, 1) * 255` → `uint8`.
    - Create a black uint8 canvas of shape `(EXPORT_CANVAS_SIZE, EXPORT_CANVAS_SIZE)
      = (2000, 2000)`. Paste `v` at the recipe's offset, clipping at the edges.
    - Unless `--no-annotate` (and not `--triage`): draw at `ANNOTATE_POS_XY` in
      `ANNOTATE_COLOR` using `ANNOTATE_FONT_NAME` at `ANNOTATE_FONT_SIZE`, three
      lines: `frame {i:05d}`, `time  {image_time.isoformat()}Z`,
      `pid   {product_id}`.
    - If `--triage`: draw the same three lines at `TRIAGE_ANNOTATE_FONT_SIZE` on
      a `TRIAGE_ANNOTATE_BG_COLOR` box, plus a `TRIAGE_FLAG_COLOR` line per
      `FALLBACK`/`CLIPPED` condition that fired for this frame and recipe.
    - Unless `--no-overlay`, and for every film frame but the first: save
      `overlay/overlay_{i:05d}.jpg` (`export.overlay_image`; JPEG quality 90, no
      chroma subsampling, about 0.4 GB per thousand frames): the film frame before
      this one in the red channel and this one in green, both the caption-free
      canvas exactly as placed for the video, so agreement is yellow and a
      misplacement shows as red and green fringes. A white-on-black caption gives
      the output frame number and both product ids. The frame after the dwell
      section is paired with the last film frame before it; the dwell stills get
      none. `--resume` re-places the frame before when it was not rendered this
      time.
    - Save `images/image_{i:05d}.png` (Pillow, mode `L`; promoted to RGB unless
      `--no-annotate`, or by `--triage` regardless).
7. Stitch: `ffmpeg -y -framerate {EXPORT_FRAMERATE} -i images/image_%05d.png
   {EXPORT_FFMPEG_ARGS} video.mp4`.

**Named recipes only.** No `--through-stage` flag; adding a new export shape means
adding a new named recipe. `--no-annotate`, `--triage`, `--compare`, `--limit`,
`--resume`, `--allow-stale` and `--db` are not export shapes — they turn off /
restyle the default annotation, run two existing recipes, truncate, finish an
interrupted run, override the stale-input refusal, and read another database
respectively.


## The dwell section

Between `DWELL_WINDOW_START` (1980-11-12 09:55:46) and
`DWELL_WINDOW_END` (1980-11-15 08:19:47) the timelapse stops: frame selection
(`placement.select_rows`) drops everything strictly inside the window, and the stills listed in
`data/inputs/dwell_sequence.json` are played instead, each held for its own
`hold_seconds` (defaulting to `config.DWELL_HOLD_SECONDS`, 4.0 s). The section
has no fixed duration — it is the sum of the enabled stills' holds.
Both endpoint frames remain as video. The cuts are hard.

Near closest approach the cadence collapses and the scan platform swings, so
those frames never read as motion; holding a few of them long enough to look at
is the point. The stills play in **the order the file lists them**, so
arranging the section is editing the file.

**The sequence file** (`dwell.load_sequence`) is the play list and nothing more:
one entry per still, one per line, in play order. An entry is one of two kinds:

```json
{"colour": ["C3492832_GEOMED", "C3492836_GEOMED", "C3492840_GEOMED"], "hold_seconds": 10, "note": "..."}
{"product_id": "C3492756_GEOMED", "hold_seconds": 10, "note": "..."}
```

- A **grey still**, `product_id`: one frame, with an optional `zoom`. How it
  looks is not in the play list: it is that frame's entry in
  `data/inputs/dwell_grey_tuning.json`, set with `inv tune-dwell`
  (`docs/reference/tools.md`, *Grey dwell still tuning*). A frame with no tuning is drawn linear between the film's own
  1%/99% points. A `stretch` key is refused on loading, naming the tuning file.
- A **colour still**, `colour`: a colour set's frames, composed by the colour
  film as `inv dwell-runs` composes it (see *Colour stills* below). It takes no
  `stretch` or `zoom`; loading refuses either. Its **reference channel** — GREEN,
  else ORANGE (`dwell.REFERENCE_FILTERS`), the channel the others are placed
  on — dates and captions it. The grey film cannot composite colour, so it
  shows the reference channel instead, drawn with that frame's tuning if it has
  one, else linear 1%/99%.
  Both films therefore have the same section: same stills, order and length.

`hold_seconds`, `note` and `enabled` (`false` benches an entry without deleting
it) are optional on either kind. An entry with both or neither of `product_id`
and `colour` fails to load, naming its position.

A grey dwell still is placed by identity — source-centred, unrotated, scaled by
its own `zoom` — and drawn by `tone.render` with its tuning: a black point, a
white point and one global curve. `zoom` defaults to `canvas / source = 2.0`, which scales
the 1000 px source to the 2000 px canvas exactly. **A dwell still is never
rotated and its scale ignores the schedule** on either side of the cut: it is a
picture being looked at, not a moment in a flyby, so it simply fills the screen.

It reads neither `histogram_norm` nor `spice_geometry` — only the pickle — so a
still is renderable whatever `qc` decided about it. All 109 current candidates
happen to be `verdict: good` and therefore have rows in both tables, but the
dwell path does not depend on that and would render an excluded frame just as
well. That per-still tuning is the hand-tuning the dwell section is allowed, and
it is confined to it.

A still is rendered once and its PNG copied for the remainder of its hold, so
ffmpeg still sees one gapless numbered sequence at a fixed frame rate.

Both exports check the sequence before rendering starts (`dwell.check`), rather
than discovering a problem part-way through a run: every frame an entry names
must be flagged `dwell_candidate` in `image_quality_labels.json`; a colour set
must use colour filters only (ORANGE, GREEN, BLUE, VIOLET), none twice, with
GREEN or ORANGE and BLUE or VIOLET; the same still may not be listed twice
(a frame may appear both in a colour still and as a grey still of its own); and
every pickle the grey film reads must exist. `check` also fills in each colour
entry's reference channel, and gives every grey still (and every colour entry's
grey stand-in) its tuning from `dwell_grey_tuning.json` — loading that file
refuses an unknown curve, a parameter outside its range, a fractional or
unordered black/white point, or a frame listed twice.

**Being a candidate is what keeps a frame in the film.** The window has already
removed these frames from the video, so a frame that is kept but left out of the
dwell sequence appears nowhere. All 93 frames inside the window are candidates
for that reason; the pool is 109 in all. As of December 2026 the sequence holds 18
stills in capture order, colour and grey interleaved, each held for the default
4 s (72 s in all): three colour stills picked by hand from `inv dwell-runs` — run
09 (1980-11-12 11:22–11:29, violet green orange), run 11 (11-12 18:02–18:07,
violet green) and run 22 (11-14 00:11–00:22, blue violet orange) — and the 15 grey
stills tuned and selected by hand in `inv tune-dwell`, 14 with `hist_blend` and one
`linear`. Two frames play twice, back to back: `C3492832` as a grey still just
before the run 09 colour still that uses it, and `C3493701` just after run 11.
Sixteen of the 109 were captured outside the window the section plays in, so
listing one makes the film jump in time. One of the current 18 is: the
section opens with `C3483201`, from 1980-11-09; four more of the 38 grey stills
on the tuning menu are outside it too (their notes say so).


## The colour film (`inv export-colour`)

The film's colour version: colour composites from the ORANGE, GREEN, BLUE and
VIOLET frames nearest in time, grey CLEAR frames in the gaps where no colour was
taken, in time order, and the dwell stills spliced in where the timelapse stops,
at `EXPORT_FRAMERATE` on a `COLOUR_CANVAS_PX` canvas (1000 px). The pixel work is `colour.py`; the run is
`export_colour.run_colour_export`. Like `inv export` it is untracked, runs no
stage, writes a fresh `output/export_colour_<stamp>/`, re-enters one with
`--resume`, narrows the frame list with `--limit`/`--since`/`--until`, and
refuses stale inputs: `input_problems` for the `colour` recipe, which is
`saturn_stabilized`'s stages plus `repair_mask`. `--allow-stale` renders anyway,
writing `stale.txt` and appending `STALE INPUTS: see stale.txt` to every caption.

**Groups.** Every GREEN film frame anchors a group, and so does every ORANGE
frame with no GREEN within `COLOUR_MAX_DT_S` (20 min; the late-Oct/early-Nov
wide-angle BLUE-VIOLET-ORANGE cycle). A group takes, per filter, up to three
frames of the same camera within `COLOUR_MAX_DT_S`, nearest first, and needs a
BLUE or a VIOLET. Channels:

| Channel | Normally | Fallback |
|---|---|---|
| R | ORANGE | G + 0.29 (G − B) (`COLOUR_R_FROM_G_MINUS_B`) |
| G | GREEN | 0.775 O + 0.225 B (`COLOUR_G_FROM_O_AND_B`) |
| B | BLUE | 1.45 × VIOLET (`COLOUR_B_PER_V`, Saturn's measured ratio) |

The fallbacks are linear in wavelength (ORANGE 591, GREEN 566, BLUE 480 nm) and
the caption names them (`R=synth`, `B=1.45V`). GEOMED DN are calibrated
reflectance with the same `REFLECTANCE_SCALING_FACTOR` for every colour filter,
so the channels need no white balance.

**Each frame of a group** is placed exactly as the film places it
(`FrameSequence.row(upto="override")` through `export._place_saturn_stabilized`,
the zoom scaled from `EXPORT_CANVAS_SIZE` to `COLOUR_CANVAS_PX`). Missing data —
exact-zero runs reaching in from the frame edge, and the untransmitted columns of
partial-readout frames (`COLOUR_TRANSMITTED_COLS`) — is filled with the
frame's median before resampling and tracked in a separately resampled validity
mask. A frame whose sky is not flat (a dropout band, say: the spread of 20 px sky-block
medians as a fraction of Saturn's median, over `COLOUR_SKY_SPREAD_FACTOR` × the
group's median and at least `COLOUR_SKY_SPREAD_MIN`) is replaced by the
next-nearest frame of its filter, or dropped. Saturn and the sky come from
`saturn_mask` on the reference channel (GREEN, else ORANGE).

**Alignment.** Each other channel is shifted onto the reference by phase
correlation over the area all channels share (soft-edged), unless the shift
exceeds `COLOUR_MAX_SHIFT_PX` or the peak is under `COLOUR_MIN_SHIFT_RESPONSE`.

**Spot repair** (`colour.refill`). Each channel's repair-mask discs
(`repair_mask`, placed and shifted exactly like that channel) are rebuilt from
the other channels: from each other channel g, the channel is predicted as mean
+ slope × (g − mean), fitted by Gaussian-weighted least squares (σ = the placed
reseau radius, at least 3 px) over the pixels where neither is patched; the
predictions are averaged, weighted towards channels that are clean there, and
blended in under a softened disc. Each filter frame is pointed differently, so
another channel usually holds real data under a given patch; where every
channel's patches overlap, the archive's own repaint is kept, and the spot is
then uncoloured. Nothing outside the discs is changed. The CLEAR frames are not
repaired (there is only one channel).

**Tone.** Black is each channel's own median sky (some frames sit 100–200 DN
below zero); white is shared by the three channels, at the
`COLOUR_WHITE_PERCENTILE` (99.7th) of the brightest channel, with 1% taken off
the bottom; one gamma, `COLOUR_GAMMA` (0.6), for all three keeps the hue. Then
each pixel's colour is pushed `COLOUR_SATURATION` (1.75) times further from its
own grey level — halfway between natural (1.0) and an earlier "enhanced" (2.5).
The white point is set per group, so every colour frame's brightest pixels
render at full scale (255) wherever Saturn is, so the film's brightness can
breathe from group to group. A group is skipped when
its frames share less than `COLOUR_MIN_OVERLAP` of the canvas once eroded for
the shifts.

**CLEAR fill** (`colour.plan_clear_fill`). A gap is two consecutive colour
frames further apart than `CLEAR_FILL_GAP_FACTOR` (2.5) × the usual spacing
there (the median of `CLEAR_FILL_NEIGHBOURS` (21) steps) and more than
`CLEAR_FILL_MIN_GAP_MIN` (60). Its CLEAR film frames shorter than
`CLEAR_FILL_MAX_EXPOSURE_S` (10 s; longer ones blow the rings out) are thinned to
the usual spacing, so the fill runs at the colour pace. CLEAR's scale factor is
10× smaller than the colour filters', so CLEAR DN are converted into the
neighbouring colour frame's DN first; black is the frame's own sky, and white
interpolates between the two neighbouring colour frames' whites, so rings and
night side come out as bright as next to them. A frame whose sky spread exceeds
`CLEAR_FILL_MAX_SKY_SPREAD` is skipped. The vidicon clips the lit crescent in
most CLEAR frames, leaving a plateau (at least 3% of Saturn within 3% of its
99.7th percentile, the clip level c); there the range from `CLEAR_FILL_KNEE` ×
c to c is lifted smoothly (smoothstep) so the plateau lands at `CLEAR_FILL_TOP`
(`0.8`, a light grey rather than near-white) rather than full white. A lower
`CLEAR_FILL_KNEE` (`0.35`) widens that lifted range downward, which is also what
raises the rings' brightness and contrast. An unclipped CLEAR frame is drawn to its own
top.

**Dwell stills.** The enabled entries of
`data/inputs/dwell_sequence.json` are rendered **first**, before the colour pass,
so that a still that cannot be made stops the run in seconds rather than at the
end of the colour pass (`export_colour.dwell_still`):

- a **colour still** is composed from its frames by `dwell_runs.compose_still`,
  exactly as `inv dwell-runs` composes it (aim shift, ECC alignment, reseau
  refill, `colour.to_rgb` at `COLOUR_SATURATION`; see *Colour stills*
  below). The film shows exactly the channels the entry names: if the composer
  skips the set, drops a channel for an uneven sky, or cannot align one, the run
  stops and names the entry, and the entry is edited — the film never quietly
  shows a different picture from the one that was picked. Every frame must have
  `spice_geometry` pointing;
- a **grey still** is drawn as the greyscale export draws it
  (`export.render_dwell_canvas`, its own tuning) and resized to
  `COLOUR_CANVAS_PX`.

Either is captioned `dwell still` with its (reference) frame's time, speed and
distance, and written to `frames/` under a name that carries everything that
decides its pixels (`export_colour.dwell_png_name`):
`dwell_colour_<id>_<id>[_<id>…].png`, or `dwell_<id>_<slug>[_zoom<z>].png`
where `<slug>` is the tuning's `tone.slug` (ids without `_GEOMED`). A resumed
run therefore never reuses a still whose entry or tuning has changed; the hold is not in the name, since it changes only how long
a still shows. `dwell.csv` records one row per rendered still: file, kind,
frames, reference, stretch, the channels used, and each channel's ECC
correction. In the sequence pass the stills are spliced in, in the file's
order, before the first frame at or after `DWELL_WINDOW_END` (only when the
frame list has frames on both sides of the window), each held for its
`hold_seconds`.

**Departure decimation.** `export_colour.decimate_range`, applied in
the sequence pass, drops every other colour/CLEAR frame (by position, not by
a fixed stride through all frames) whose own time falls in
`[COLOUR_DECIMATE_START, COLOUR_DECIMATE_END)` — 1980-11-26 16:35:47 to
1980-12-15 13:26:59, the late-departure leg judged too slow and uneventful at
full cadence. Frames outside the window are untouched. This drops real frames
from the final sequence; passes 1–3 still compose and write every frame (so
render time is unaffected), and the drop happens only when the sequence is
assembled.

**Output.** `frames/colour_<tag>.png`, `frames/clear_<tag>.png` and the dwell
stills' `frames/dwell_*.png`, where `<tag>` is `YYYYmmdd_HHMMSS_<product_id>`
of the frame's time (a colour frame's is its reference channel's) and the
sequence's sort key; `groups.csv` (one row per group: its channels' product ids,
the fallbacks, the frames rejected, each channel's shift and response, or why it
was skipped), `clear_frames.csv` and `dwell.csv`; `images/image_NNNNN.png` and `frames.csv`
(the `FrameManifest`, kinds `colour`, `clear` and `dwell`), rebuilt on every run;
`video.mp4`. Two groups can produce the same frame: when a group's reference
channel fails the sky test and its replacement is another group's anchor, both
write that anchor's file, the later write stands, and the frame counts once
(both groups keep a row in `groups.csv`). Every frame carries a caption,
built by `colour.caption_text` and drawn by `colour.caption` bottom left in
`COLOUR_CAPTION_RGB` (cornflower blue), e.g.
`09/01/1980 12:03 AM   span  3 min   15.225 km/s    96,578 thousand km`:
the UTC date and 12-hour time (no timezone label); a middle field — a colour
frame's `span` (the spread of its channels' capture times, in minutes),
`dwell still`, or blank on a CLEAR frame; the spacecraft's speed relative to
Saturn (`spice_geometry.speed_km_s`, 5 significant figures) and its distance
from Saturn in thousands of km (`distance_km`). Filter names are not shown.
Every field is padded to a fixed number of characters and each character is
drawn centred in its own fixed-width cell (`px(12)`), because the Hershey font
is proportional: drawn as one string, a field changing width would shift
everything after it. So no part of the caption moves from frame to frame. The
thousands separator is drawn as a stroke descending below the baseline rather
than as the font's comma, which at this size is a dot indistinguishable from a
decimal point. The 2026-12-19 render was 2,494 output frames — 1,524 colour,
250 CLEAR and 720 dwell (18 stills of 4 s) — or 4:09 at 10 fps, after the
departure decimation.

Pixel-sized constants in `colour.py` (kernel sizes, the shift limit, the caption)
are written for a 1000 px canvas and scaled by `COLOUR_CANVAS_PX / 1000`.


## Colour stills (`inv dwell-runs`)

A review output for choosing dwell stills, not a stage: nothing reads it and it
has no table. It depends on `ingest` and `repair_mask`, reads `spice_geometry`,
and takes about a minute. Running it changes nothing in the film. A colour still
chosen from it reaches the film by listing its frames (the `product_ids` column
of `index.csv`) as a `colour` entry in `data/inputs/dwell_sequence.json`; the
colour film then composes it with the same function, so the film shows the same
picture, captioned. Frames used by an entry of the sequence, including every
channel of a colour still, are labelled "selected" on their sheets.

**Runs.** The dwell candidates (`dwell_candidate` in the labels file, 109) in
time order, split wherever the camera changes or the gap to the previous
candidate exceeds `DWELL_RUN_MAX_GAP_S` (15 min; the measured gaps are either
≤ 12.8 min or ≥ 16 min). There are 27 runs, from single frames to 18.

**Colour sets.** Within a run, a set grows while the next colour-filter frame is
within `COLOUR_MAX_DT_S` of the set's first frame, aimed within
`DWELL_COLOUR_MAX_AIM_PX` (250 source px) of it, and not a repeat of a filter
already in the set. The aim is the shift in Saturn's predicted position
(`spice_geometry.saturn_row/col`). CLEAR and CH4 frames neither join nor break a
set. A set makes a still when it has GREEN or ORANGE and BLUE or VIOLET, as a
film colour group must.

**A still** (`dwell_runs.compose_still`) uses the colour film's pixel work, with
one difference: these frames are not in the ORB solve, so each channel is placed
by its aim shift relative to the reference channel (GREEN, else ORANGE)
(`colour.place_source`, `colour.place_mask`), then aligned by ECC. ECC fits a
translation by correlation coefficient, coarse to fine at 8×, 4×, 2× and 1×, so
a filter's different brightness does not matter. The pointing alone leaves
channels 2–56 px apart, more than the film's ±25 px phase correlation accepts
and too smooth a scene for its response test. A channel is left out when its
fit's correlation is below `DWELL_COLOUR_MIN_ECC` (0.94) or the correction
exceeds `DWELL_COLOUR_MAX_CORRECTION_PX` (60). A channel with an uneven sky is
also left out, by the film's `sky_spread` rule. If no blue channel or fewer than
two channels survive, the set is skipped. Otherwise, the channels are repaired
under their reseau discs (`colour.refill`) and toned by `colour.to_rgb` at
`COLOUR_SATURATION`, with the film's synthetic green or red where one is
missing. Stills are written at `COLOUR_CANVAS_PX` with no caption. Current
result: 11 stills from 17 sets.

**Output**, `output/dwell-runs/` (the task removes only the `run_*`
directories and `index.csv` it wrote before):

```
run_NN_<date>_<HHMM[-HHMM]>_<WA|NA>_<n>frames/
  NN_HHMM_<FILTER>_<id>.png             the dwell-options five-stretch sheet
  colour_K_HHMM-HHMM_<filters>.png      a colour still (filters as V/B/G/O)
index.csv                               one row per file or skipped set: times,
                                        filters, products, each channel's ECC
                                        correction, and what was left out and why
```

Every name sorts chronologically: runs by number, frames by number within a
run, and colour stills after the frames.
