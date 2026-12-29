# Turn 4 Plan: Saturn-Centered Export

Implementation plan for `turns/4/brief.md`.

Everything lives in `src/voyager_flyby/export.py` — a single untracked module,
no new stage, no new table, no schema change. The work is: generalize frame
placement, add a second recipe, add a compare mode that shares pickle loads,
and report progress honestly.


## 0. Ground truth from the current code and data

1. **`render_frame(image, p01, p99)`** (`export.py:56`) does two things at once:
   rescales by the stored thresholds *and* pastes at a hardcoded centred offset.
   Centring needs the paste offset to vary per frame, so these must separate.
2. **The paste is currently unclipped** — `canvas[o:o+size, o:o+size] = v` only
   works because the offset is a fixed 500. Any variable offset needs real
   clipping arithmetic on both source and destination.
3. **`run_export` hardcodes `name != "basic"`** (`export.py:86`) and builds one
   `images/` directory. Both need to become recipe-driven.
4. **Frames are written `mode="L"` then `.convert("RGB")`** (`export.py:126`) —
   the conversion is unconditional even though annotation is the only thing
   needing colour.
5. **Export set is 9,802 frames** after the camera-by-date filter, out of 14,453
   `is_used`.
6. **Measured cost** (20 real frames, load + rescale + paste + PNG write):
   0.178 s/frame RGB at 542 KB; 0.098 s/frame grayscale at 343 KB.
7. **Required shifts**: median 142 px, p90 377 px, p99 905 px, max 9,150 px.
   382 frames (3.9%) shift far enough to leave the canvas partly or wholly;
   210 frames (2.1%) have Saturn's centre outside the source frame entirely.
8. **`select_camera` and the ordering are already correct** and must be shared
   verbatim between recipes — the A/B is only honest if the frame list is
   identical.


## 1. Decisions taken (small gaps, resolved here)

- **Split `render_frame` into `rescale` + `paste_on_canvas`.** `rescale` returns
  the uint8 source; `paste_on_canvas(v, offset)` does clipped placement. The
  existing `render_frame` stays as a thin wrapper so its three tests keep
  passing unchanged.
- **Recipes become a dict**, `RECIPES = {"basic": ..., "saturn_centered": ...}`,
  each supplying only a paste-offset function. Everything else — selection,
  ordering, rescale, annotation, encoding — is shared. This is what keeps the
  comparison meaningful.
- **Offset convention.** `basic` returns the fixed `(500, 500)`.
  `saturn_centered` returns `(canvas/2 − saturn_col, canvas/2 − saturn_row)`,
  rounded to int. With Saturn at the source centre the two agree, which is a
  useful invariant to test.
- **Rounding, not sub-pixel.** Integer paste offsets. Sub-pixel resampling would
  add interpolation blur to every frame to remove at most half a pixel of
  jitter, against a residual error of ~11 px. Not worth it.
- **Grayscale by default, RGB only when annotating** (brief Q1). Halves runtime
  and disk; `ANNOTATE_COLOR` is a blue and needs RGB, so `--annotate` promotes.
- **`--compare` is a flag, not a recipe** (brief Q2). It does not change what a
  recipe does; it runs two of them over one frame list. `SPEC.md` gets a note
  recording why this does not violate "named recipes only" — the banned thing
  was flags that reshape a pipeline.
- **PNGs are kept** (brief Q3), matching current behaviour.
- **`--limit N` for slice runs** (brief Q4). Takes the first N frames after
  selection so a ~500-frame look costs a minute instead of half an hour.
  Deliberately not a "shape" flag — it truncates, it does not reconfigure.
- **A missing geometry row falls back to source-centered** and increments a
  counter reported at the end, rather than raising. Currently zero frames.


## 2. `export.py` changes

### Placement

```python
def rescale(image, p01, p99) -> np.ndarray:            # uint8 1000x1000
def paste_on_canvas(v, offset) -> np.ndarray:          # clipped, uint8 2000x2000
def render_frame(image, p01, p99) -> np.ndarray:       # unchanged wrapper: basic's offset
```

`paste_on_canvas` clipping, the part most likely to be wrong:

```python
r0, c0 = offset
sr0, sc0 = max(0, -r0), max(0, -c0)          # first source row/col that lands on canvas
dr0, dc0 = max(0, r0), max(0, c0)            # where it lands
h = min(src_h - sr0, canvas - dr0)
w = min(src_w - sc0, canvas - dc0)
if h > 0 and w > 0:
    canvas[dr0:dr0+h, dc0:dc0+w] = v[sr0:sr0+h, sc0:sc0+w]
```

A fully off-canvas frame yields `h <= 0 or w <= 0` and stays black. That is the
documented clip-and-carry-on behaviour, not an error.

### Recipes

```python
def _offset_basic(row) -> tuple[int, int]
def _offset_saturn_centered(row) -> tuple[int, int] | None   # None -> fall back
RECIPES = {"basic": _offset_basic, "saturn_centered": _offset_saturn_centered}
```

The row query grows a `LEFT JOIN spice_geometry` so both recipes read one row
shape. `LEFT` matters: a missing geometry row must not silently drop a frame
from the list and desynchronize the comparison.

### `run_export`

Signature grows `compare: bool = False`, `limit: int | None = None`. Structure:

1. Resolve recipe names: `[name]`, or `["basic", "saturn_centered"]` for compare.
2. Build the frame list **once** (select, filter, order, truncate to `limit`).
3. Create `out_dir`; one `images_{recipe}/` per recipe, or plain `images/` for a
   single recipe (keeps existing layout and the ffmpeg glob).
4. Loop frames: load the pickle **once**, `rescale` once, then per recipe
   compute the offset, paste, annotate, save.
5. Encode one video per recipe: `video.mp4`, or `video_{recipe}.mp4` in compare.
6. Print a summary: elapsed, frames, frames/s, output bytes, fallback count,
   and how many frames clipped.

Progress line every 200 frames with rate and ETA — a 27-minute run must not look
hung.

### Output layout

```
output/export_basic_{stamp}/           images/            video.mp4
output/export_saturn_centered_{stamp}/ images/            video.mp4
output/export_compare_{stamp}/         images_basic/      video_basic.mp4
                                       images_saturn_centered/
                                                          video_saturn_centered.mp4
```


## 3. `tasks.py`

```python
@task
def export(c, name="basic", annotate=False, compare=False, limit=None):
    """Run the untracked export (recipes: basic, saturn_centered)."""
```

`limit` arrives as a string from invoke; coerce to `int` before passing.


## 4. Tests (`tests/test_export.py`)

Existing tests must pass untouched — that is the check that `basic` is
unchanged.

New, all pure-arithmetic and fast:

- `paste_on_canvas` with zero offset → source in the top-left corner.
- With the `basic` offset → identical to the current `render_frame` output.
- Partial clip on each of the four edges: correct sub-rectangle lands, and the
  rest of the canvas stays black.
- Fully off-canvas offset → all-black canvas, no exception.
- Negative and beyond-canvas offsets both handled (the 2.1% off-frame case).
- `_offset_saturn_centered` with Saturn at (499.5, 499.5) equals `_offset_basic`
  — the invariant that says the two recipes agree when there is nothing to correct.
- `_offset_saturn_centered` with Saturn left of centre shifts the paste right,
  and vice versa. Sign errors here are the most likely bug and would be obvious
  in the video but are cheaper to catch in a test.
- Unknown recipe name still raises, with both names in the message.
- A compare run over a tiny fixture DB produces two image directories with
  **equal frame counts** and identical `product_id` ordering.
- A row with no `spice_geometry` falls back to the `basic` offset.


## 5. `SPEC.md` updates

- *Export & compilation*: document `saturn_centered` (offset formula, clipping
  rule, fallback), the compare mode and its output layout, grayscale-by-default,
  and `--limit`.
- Record the "named recipes only" clarification: `--compare` and `--limit` do
  not reshape a pipeline, so they are consistent with the rule's intent.
- Note that `basic` is unchanged and remains the reference.


## 6. Order of work

1. Split `rescale` / `paste_on_canvas`; keep `render_frame` as a wrapper. Run
   the existing export tests — they must pass with no edits.
2. Add the clipping tests, including the sign checks.
3. Add the recipes dict and the `LEFT JOIN`.
4. Add compare mode, `--limit`, grayscale default, progress and summary.
5. **`inv export --name saturn_centered --limit 500`** — about a minute. Extract
   a few stills and confirm Saturn sits at canvas centre before spending 27
   minutes.
6. `inv export --compare --limit 500`, confirm both directories have equal
   counts and the A/B looks right.
7. Full `inv export --compare` once the slice is confirmed.
8. `SPEC.md`; `uv run pytest`; `ruff`.


## 7. Risks

- **Sign error in the offset** is the likeliest bug: it would double the apparent
  motion instead of removing it, and would look plausible at a glance. Covered
  by a direct test and by the slice run before the full one.
- **Row/col vs y/x transposition** between `saturn_col/row` and numpy indexing.
  `saturn_row` is the first array axis. The 90°-rotation flavour of this bug is
  caught by the asymmetric clip tests.
- **Compare mode desynchronizing** the two frame lists would invalidate the
  whole comparison. Prevented by building the list once and asserting equal
  counts in a test.
- **Disk**: a full compare run writes ~6.9 GB of PNGs (grayscale). `output/` is
  gitignored, but it is worth the summary line so it is not a surprise.
- **ffmpeg's `-i image_%05d.png`** requires gapless numbering from 00000. Frame
  numbering is per output directory and must stay contiguous even when a frame
  falls back or clips — neither skips a frame, so this holds, but it is the
  reason nothing is ever silently dropped.
