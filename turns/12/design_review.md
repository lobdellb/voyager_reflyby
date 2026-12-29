# Design review — has bolting things on corrupted the design?

Short answer: **the stage layer is in good health and should be left alone. The
export layer has eroded badly and is now the thing that makes the codebase feel
icky.** Every recent turn added capability by threading one more parameter
through `run_export`, and the accumulated threading is what produced CR-1 and
CR-2 in `code_review.md`.

This document says where the erosion is, what caused it, and proposes a design
that fixes it — including the migration order, because the value of a redesign
here is not elegance, it is that future work items 4, 5 and 7 stop being hard.

---

## 1. What has *not* eroded

Worth establishing first, because the answer to "should I rewrite this?" is
mostly no.

- **The stage abstraction has held for eleven turns.** `Stage(name, depends_on,
  run(conn))` plus a two-state `pipeline_state` table is about as small as a
  resumable pipeline can be, and eight stages later it still has no flags, no
  lifecycle hooks, no partial states, no migration machinery. Adding `spice` and
  `saturn_centered_scaled` required no change to `pipeline.py`. That is the test
  of an abstraction and it passed.
- **The pure-maths modules are the right shape.** `scale_schedule.py`,
  `spice_geom.py` — numpy only, no DB, no Pillow, no SPICE, unit-tested without
  fixtures, running in pre-commit. Every hard-won empirical fact in this project
  lives in a comment next to the code it constrains.
- **The "one table per stage, keyed by `product_id`" rule** still lets you trace
  any number back to the stage that made it, in SQL, without reading code.
- **Storing raw responses** (`opus_json`, `cmatrix_json`, `state_json`,
  `data/external/**`) so new derived fields are queries. Already paid for itself.

Leave all of this alone.

---

## 2. Where the erosion actually is

### 2.1 The export has four renderers for one operation

| function | what it does | status |
|---|---|---|
| `paste_on_canvas` | array → black canvas at an offset | live, correct, the primitive |
| `render_frame` | rescale + paste source-centred | **dead** (tests only) |
| `crop_resize` | crop → resample → return `(array, offset)` | **dead** (tests only) |
| `place_on_canvas` | crop → resample → rotate → return a **full canvas** | live |
| `render_dwell_canvas` | stretch → resize → paste | live, a fifth path |

Two of the five are dead, and — as CR-5 records — **the dead one has the correct
shape**. `crop_resize` returns an array plus an offset, so quantization can
happen before the paste and the uncovered canvas is 0 by construction.
`place_on_canvas` returns a filled canvas, which forces the caller to quantize
*after* pasting, which is exactly the bug in the shipped video.

That is not an accident of one commit. It is what happens when a feature
(rotation, turn 7) is added by writing a new function beside the old one and
switching the call site, rather than by extending the old one.

### 2.2 The rescale moved, and nobody noticed the semantics moved with it

```python
if placement.zoom == 1.0 and not placement.rotation_deg:
    canvas = paste_on_canvas(rescale(image), offset)   # quantize → paste
else:
    canvas = rescale(place_on_canvas(image, ...))      # paste → quantize
```

Two branches, algebraically identical *for pixels the source covers* — which is
what `test_unrotated_path_reproduces_crop_resize` asserts — and different for
every pixel it does not. On the approach and departure legs the source covers
15% of the canvas, so the branches differ on 85% of the frame.

The deeper point: **`if zoom == 1.0` is a performance optimisation that acquired
semantics.** It exists to skip a resample. It ended up deciding what colour the
background is. Any fork in a pipeline that is justified on performance grounds
and not enforced to be behaviour-preserving is a bug waiting for a `p01 < 0`.

### 2.3 The timeline is implicit, and lives inside a `for` loop

```python
for position, row in enumerate(frames):
    if position == dwell_at:
        index = _render_dwell_section(...)
    index += 1
```

There are now two counters (`position` into the source list, `index` into the
output frames) that advance at different rates, and the relationship between them
is maintained by hand inside the render loop. That is what breaks under
`--limit` and `--since` (CR-2).

`SPEC.md` says this plainly and honestly:

> the export frame list is **not** yet a general timeline. It is still a query
> ordered by `image_time`, with the dwell window cut out of it and a block of
> held stills spliced in at the cut. Generalizing that into an ordered list of
> segments is work item 7 has to do.

The judgement to defer it was reasonable. The cost has now been paid twice
(a silent bug, and item 7 blocked), which is usually the signal to stop
deferring.

### 2.4 `saturn_centered_scaled` is a stage, a table, and a recipe — and they no longer mean the same thing

The architecture promises: *"Every stage's output lives in a table named after
the stage so a reader can trace data → source without inspection."* That holds on
the producer side. On the consumer side it has broken:

- the table `saturn_centered_scaled` is read by **two** recipes,
  `saturn_centered_scaled` and `saturn_stabilized`;
- the stage now computes rotation, which the name does not mention;
- the recipe named after the table deliberately ignores one of its columns.

So the name resolves to three different scopes and a reader has to know which one
you mean. The table is really `frame_placement` — "where does this frame go, how
big, how turned" — and it should say so.

### 2.5 The stage table mixes decisions with precomputed arithmetic

`saturn_centered_scaled` has 15 columns. Four are *decisions* the export must
obey (`zoom`, `rotation_deg`, `center_row`, `center_col`), one is provenance
(`centering`), four are *diagnostics* worth querying (`regime`, `theta_deg`,
`output_scale_deg_px`, `displayed_diameter_px`), and five are **arithmetic the
consumer redoes anyway** (`paste_row`, `paste_col`, `scaled_saturn_col`,
`scaled_saturn_row`, `crop_window_px` — CR-6).

A table that mixes "the contract" with "a scratchpad from when the contract was
different" is one where you cannot tell, from the schema, what you are allowed to
change.

### 2.6 `triage.py` is three modules wearing one hat

485 lines doing:

1. **five stretch functions** — which are *not* diagnostics: `STRETCH_BY_NAME` is
   read by `export.render_dwell_canvas` and every held still in the film is
   rendered through them;
2. **statistics + a classifier** — genuinely diagnostic;
3. **a contact-sheet renderer, a candidate-set builder, and a runner** — a tool.

Because (1) is in here, `export` imports `triage`; because the candidate-set
builder needs the camera rule, `triage` imports `export` — from inside a function
body, to hide the cycle (CR-11). The film's brightness code and the review tool's
brightness code being the same functions is *correct and deliberate* ("what you
chose from is what you get"). Them living in the review tool is not.

### 2.7 Two readers for "the single quality input"

`qc.load_labels(path)` validates the document and raises. `triage.load_labels()`
takes no path, silently returns `{}` when the file is missing, validates nothing.
Both parse `data/inputs/image_quality_labels.json`, which `SPEC.md` calls "the
**single** quality input". `dwell.load_sequence()` is a third loader for the
sibling file with a fourth error policy.

### 2.8 Selection policy is scattered across three modules

Deciding whether a frame is in the film currently requires:

- `qc` → `is_used` (a stage);
- `export.select_frames` → camera-by-date, filter exclusions, since/until/limit,
  the dwell-window cut;
- `export.select_camera` → the degraded-window camera override, which
  `scale_schedule.in_degraded_window` supplies and `triage.dwell_window_ids`
  reaches back into `export` to reuse.

Three modules and one hidden import cycle to answer one question.

---

## 3. Proposed design

Two new concepts. Everything else is moving code.

### 3.1 A `Shot` — one entry in the output timeline

```python
@dataclass(frozen=True)
class Shot:
    product_id: str
    image_time: datetime
    kind: str                # 'video' | 'dwell'
    zoom: float
    rotation_deg: float
    center_row: float        # source pixel that lands at the canvas centre
    center_col: float
    stretch: str             # 'pipeline' (uses histogram_norm) | 'wide' | 'asinh' | ...
    repeat: int = 1          # output frames this shot occupies
    centering: str = ""      # provenance, for frames.csv
```

`repeat` is the whole of item 7's mechanism, generalised from the thing the dwell
section already does. A video frame is `repeat=1`; a 3 s hold is `repeat=90`; a
slowed-down approach is `repeat=2`. The renderer does not need to know which.

### 3.2 A `timeline` module — all selection, no pixels

```python
# voyager_flyby/timeline.py
def build(conn, recipe, *, limit=None, since=None, until=None,
          dwell_entries=None) -> list[Shot]:
```

It absorbs `select_frames`, `select_camera`, `split_at_dwell`, the dwell splice,
and the `_place_*` recipe functions. It returns a list. It imports numpy and
sqlite3 and nothing else — **no Pillow** — so the entire selection layer is
unit-testable without rendering a pixel, which it currently is not.

`--limit` truncates the *timeline*, so the dwell section is either present or
visibly absent. CR-2 becomes unrepresentable.

Recipes become placement policies over a DB row:

```python
RECIPES = {
    "basic":                  lambda row: (1.0, 0.0, SRC_C, SRC_C),
    "saturn_centered":        lambda row: (1.0, 0.0, row["saturn_row"], row["saturn_col"]),
    "saturn_centered_scaled": lambda row: (row["zoom"], 0.0, row["center_row"], row["center_col"]),
    "saturn_stabilized":      lambda row: (row["zoom"], row["rotation_deg"], row["center_row"], row["center_col"]),
}
```

Now "recipes differ in one thing only" is enforced by the signature instead of
asserted in a docstring.

### 3.3 A `render` module — one function, one order of operations

```python
# voyager_flyby/render.py
def shot(image: np.ndarray, shot: Shot, p01: float, p99: float) -> np.ndarray:
    """float32 source -> uint8 canvas. One path, no zoom special case."""
    crop, offset = crop_resize(image, shot.zoom, shot.center_row, shot.center_col)
    if shot.rotation_deg:
        crop, offset = rotate_about(crop, offset, shot.rotation_deg)
    v = stretch.apply(shot.stretch, crop, p01, p99)      # -> uint8
    return paste_on_canvas(v, offset)                     # black canvas, always
```

Fixed order, every time: **crop → resample (float32) → rotate → quantize →
paste**. Quantization before the paste means the uncovered canvas is `uint8` 0 by
construction. CR-1 does not get fixed; it becomes impossible to write.

`shot.stretch` also collapses the two render paths that exist today: a video
frame is `stretch='pipeline'` using stored `p01`/`p99`; a dwell still is
`stretch='flat'` computing its own. `render_dwell_canvas` disappears.

Keep the `zoom == 1.0` fast path if it measures — but as a guarded shortcut
inside `crop_resize`, with a test asserting it is bit-identical to the general
path, so it can never again acquire semantics.

### 3.4 Supporting moves

- **`stretch.py`** — the five stretch functions, out of `triage.py`. Consumed by
  `render`, `triage`, and the notebooks. Kills the `export ↔ triage` cycle.
- **`labels.py`** — one reader for `image_quality_labels.json`, with one error
  policy. `qc`, `triage.dwell_ids`, `triage.excluded_ids`, and `dwell.validate`
  all call it. Fold `dwell.load_sequence` in beside it.
- **Rename the stage/table to `frame_placement`** and drop the five unread
  columns (CR-6). Schema change ⇒ drop table and re-run: seconds.
- **`notebook-frame-placement`** — the missing eighth notebook (D-3). Overlay the
  predicted limb on the *rendered canvas*, not the source. That is the acceptance
  test `notebook-spice` is for `spice`, and the one that would have shown CR-1 on
  sight.

### 3.5 Resulting layout

```
src/voyager_flyby/
├── config.py
├── db.py
├── pipeline.py
├── labels.py        NEW   one reader for the curated inputs
├── stretch.py       NEW   the five stretches (moved out of triage)
├── spice_geom.py          unchanged
├── scale_schedule.py      unchanged
├── timeline.py      NEW   all selection: -> list[Shot]
├── render.py        NEW   one Shot -> one uint8 canvas
├── export.py        SHRINKS to orchestration: timeline -> render -> PNG -> ffmpeg
├── dwell.py               shrinks; loading moves to labels.py
├── triage.py              shrinks to stats + classifier + contact sheet
├── stages/                unchanged except the rename
└── io/                    unchanged
```

`export.py` goes from 804 lines to roughly 250, and the part of it that is hard
to test (Pillow, ffmpeg, the filesystem) stops being tangled with the part that
is easy to test (which frame, where, how big).

---

## 4. Migration order

Each step ships on its own and leaves the tree green. Do not do this as one turn.

1. **Fix CR-1 in place** — pass a fill value of `p01` into the float canvas in
   `place_on_canvas`, add the corner-pixel test from `code_review.md`, re-render.
   One afternoon. Do this **before** any refactor: it is in the shipped video,
   and it may well be a large part of what future item 6 is chasing.
2. **Extract `stretch.py` and `labels.py`.** Pure moves; the cycle and the
   duplicate readers go away. Low risk.
3. **Extract `timeline.py`** with `Shot`. Port the recipes. `run_export` becomes
   a loop over shots. CR-2 and CR-3 die here. This is the step that unblocks item
   7 and it is worth doing for that alone.
4. **Extract `render.py`**; delete `render_frame`, `_offset_*`,
   `render_dwell_canvas`, and their tests; make `crop_resize` the one renderer.
   CR-1's *cause* dies here.
5. **Rename to `frame_placement`, drop the dead columns**, add the notebook.
   Cosmetic and cheap; do it last so a rebuild happens once.

---

## 5. What this buys the remaining work items

- **Item 4 (registration + CoG re-centring).** A registration offset is a
  correction to `center_row`/`center_col`. With `Shot`, it is one more producer
  writing two floats into the placement table, and `timeline` composes it. With
  today's code it is another parameter threaded through `run_export` and another
  branch in the zoom fork.
- **Item 5 (brightness).** A frame-to-frame-coupled normalizer means the stretch
  stops being a pure function of one image. `stretch.apply(name, crop, p01, p99)`
  already takes its thresholds as arguments, so a coupled model is a change to
  who computes them, not to the renderer. It also needs the background to be
  *actually black* to judge anything — CR-1 blocks it.
- **Item 6 (filters).** Should not be started until CR-1 is fixed and the film
  re-watched. A full-screen border stepping up to 175 grey levels between
  adjacent frames is a bigger flicker source than any passband difference, and
  it is coming from the renderer.
- **Item 7 (time warping).** Is `repeat`. That is the entire feature, once the
  timeline exists.

---

## 6. Verdict

The design is not corrupted. It is **half-migrated**, in one place, and the
half-migration is load-bearing.

The stage layer is a good design that survived eleven turns of growth without
amendment. The export was written when a recipe was a paste offset, and it has
since absorbed scaling, rotation, degraded-pointing windows, per-still stretches,
a manifest, and a dwell section — each added beside the previous mechanism rather
than through it. Nothing was removed. The result is five renderers, two placement
vocabularies, a timeline held together by two hand-maintained counters, and a
performance fork that quietly decides what colour the sky is.

The fix is not a rewrite. It is **finishing the migration that turns 5 and 7
started**: one `Shot`, one renderer, one fixed order of operations. That is
perhaps a week of work, most of it deletion, and three of the five remaining work
items get materially easier on the far side of it.
