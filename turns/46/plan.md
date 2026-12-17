# Turn 46 — plan

## Shape

There is no new stage or table, and nothing is written to the database. The tool
reads `image_metadata` read-only for each still's time, camera, filter and exposure.

- **New `src/voyager_flyby/tone.py`.** Black and white points, the five curves, and
  the tuning file's format. It is pure numpy, and the only place the curves exist.
  The tool and both films call it.
- **New `src/voyager_flyby/tune_dwell.py`.** The tool's logic, with no Flask: saving
  a still, and adding or removing it in the play list.
- **New `src/voyager_flyby/tune_dwell_server.py`** and `tune_dwell_static/`
  (`index.html`, `app.js`, `style.css`). A thin Flask wrapper, as
  `annotate_server.py` is for `annotate.py`.
- **Changed:** `dwell.py`, `export.py`, `export_colour.py`, `triage.py`,
  `config.py`, `tasks.py`, and the two files in `data/inputs/`.

## `src/voyager_flyby/tone.py`

- **`Tone`** (frozen dataclass): `curve: str = "linear"`, `black: int | None = None`,
  `white: int | None = None`, `params: dict[str, float]` (empty by default). `Tone()`
  is the untuned still. Its black and white of `None` mean the film's own
  `stretch.percentile_thresholds(image)`, so the default is exactly the main
  film's 1%/99%.
- **`CURVES`**: one spec per curve. Each parameter has a neutral value, a range and
  a slider step. The page builds its sliders from this table, so ranges live in
  one place.

  | curve | parameters (neutral, range) | y(x), x in 0–1 |
  |---|---|---|
  | `linear` | — | x |
  | `power` | `g` (1, 0.2–5) | x^g |
  | `s_curve` | `centre` (0.5, 0–1), `strength` (0, 0–20) | (L(k(x−c)) − L(−kc)) / (L(k(1−c)) − L(−kc)), L the logistic; x when k < 1e-3 |
  | `bump` | `centre` (0.5, 0–1), `width` (0.12, 0.02–0.5), `amount` (0, −0.9–10) | (x + A·G(x)) / (1 + A·G(1)), G the integral of the Gaussian from 0, in closed form with `erf` |
  | `hist_blend` | `amount` (0, 0–1) | (1 − a)·x + a·F(x), F the counted pixels' cumulative fraction |

  - Every curve is exact, with no lookup table. Each is linear at its neutral
    values, rises monotonically, and runs from 0 to 1.
  - **`hist_blend`'s F** is the mid-rank cumulative fraction of the counted pixels
    between the black and white points. It is anchored at (0, 0) and (1, 1) and
    interpolated between distinct values. So at `amount` 1 the result is ordinary
    histogram equalisation, and equal DN always map to equal output.
- **`counted_mask(image)`**: the pixels every histogram and the blend count. These
  are the frame minus the 20 px border (`stretch.border_roi`, the same margin as
  the 1%/99% points), above the −40 DN missing-data floor and below
  `config.TONE_SATURATED_DN` (32767).
- **`render(image, tone, counted=None) -> uint8`**:
  - x = clip((DN − black) / (white − black), 0, 1), computed in float64;
  - y = curve(x);
  - output = `rint(255·y)`.

  Missing data clips to black and saturation to white. A degenerate untuned frame
  (white ≤ black) renders black, as `triage` does. `counted` lets the server pass
  cached sorted values instead of re-sorting a million pixels on every slider
  move.
- **`histograms(image, tone)`**: the numbers the page draws.
  - **before:** counts over a DN axis. The axis spans the counted pixels' 0.1%
    to 99.9%, widened to include the black and white points, plus 5% each side.
    It uses up to 256 bins, but never finer than 1 DN, so integer data doesn't
    comb.
  - **curve:** samples of the curve between black and white, for the overlay.
  - **after:** 256 counts of the output levels over the same counted pixels.
- **`validate(tone)`**, which raises `ValueError` with a message the tool shows. It
  refuses:
  - an unknown curve;
  - missing or extra parameters, or a parameter out of range;
  - only one of black and white set;
  - a black or white point that isn't a whole number;
  - black not below white.
- **`slug(tone)`**: `"default"` for `Tone()`. Otherwise `<curve>-<first 8 hex of
  sha1>` of the canonical JSON (sorted keys). Equal settings give equal slugs,
  and the order of parameters doesn't matter.
- **The tuning file**:
  - `load_tuning(path=config.DWELL_GREY_TUNING_JSON)` returns `Tuning(menu: list[str],
    tones: dict[str, Tone], notes: dict[str, str])`. It validates every still and
    raises, naming the product, on a bad one or a duplicate.
  - `save_tuning(path, tuning)` writes one still per line and replaces the file
    atomically (temp file, then rename).

  The format:

  ```json
  {
    "description": "...",
    "stills": [
      {"product_id": "C3483201_GEOMED", "note": "11-09, before the dwell window (KI-19 if selected)"},
      {"product_id": "C3492756_GEOMED", "curve": "bump", "black": 0, "white": 1400, "params": {"amount": 3.0, "centre": 0.7, "width": 0.1}}
    ]
  }
  ```

  A still with no `curve`, `black`, `white` or `params` is untuned. Resetting a
  still in the tool removes them and keeps its `note`.

## `src/voyager_flyby/tune_dwell.py`

- **`still_info(conn, pids)`**: time, camera, filter and exposure from
  `image_metadata`.
- **`selected(doc)`**: the product IDs of enabled grey entries in the play list.
  A colour still never makes a frame "selected", even if that frame is one of
  its channels: a frame may be both.
- **`set_selected(doc, pid, on, dates)`**:
  - **on**, when a benched grey entry for the still exists: drop its `enabled`
    key.
  - **on**, otherwise: insert `{"product_id": pid}` before the first entry dated
    later than the still, or append it. A grey entry is dated by its own frame; a
    colour entry by its reference channel (`dwell.reference_filter`).
  - **off:** remove the still's grey entries.

  Colour entries, other grey entries, holds, notes and order are never touched.
- **`write_play_list(path, doc)`** writes the layout the file has now: the
  description, then one `json.dumps(entry)` per line. A test pins the checked-in
  file round-tripping byte for byte. Before writing, the new document is parsed
  with `dwell`'s loader and validated against the dwell candidates; an invalid
  list is refused, never written. The file is replaced atomically.
- **`save(pid, tone_or_none, selected, tuning_path, sequence_path, conn)`**:
  re-reads both files from disk, sets or clears the still's tone, sets its
  selection, validates, and writes the tuning file, then the play list. Because
  it re-reads first, a hand edit made while the tool was open survives.

## `src/voyager_flyby/tune_dwell_server.py`

`create_app(conn_factory, images_dir=None, tuning_path=None, sequence_path=None)`
opens a connection per request, as the jump tool does. It caches the image pickles
and the sorted counted pixels per still with `lru_cache`.

| route | answers |
|---|---|
| `GET /` | `index.html` (static files from `tune_dwell_static/`) |
| `GET /api/curves` | `CURVES`: names, parameters, neutral values, ranges, steps |
| `GET /api/stills` | the menu in time order: ID, time, camera, filter, exposure, note, tuned, selected |
| `GET /api/still/<pid>` | the same plus the saved tone and the default 1%/99% points |
| `GET /api/still/<pid>/render.png?…` | `tone.render` for the tone in the query, as a fast-compressed PNG. No query means `Tone()`: the left image |
| `GET /api/still/<pid>/stats?…` | `tone.histograms` for the same query |
| `GET /api/still/<pid>/dn.bin` | the raw DN as little-endian float32, row-major, for the hover readout only |
| `POST /api/still/<pid>/save` | `{tone or null, selected}` goes to `tune_dwell.save`, which responds with the new state |

The query is `curve`, `black`, `white` and `p_<name>` for each parameter. A tone
that fails `tone.validate` gets a 400 with its message, and nothing is rendered or
written. A still not on the menu gets a 404.

## The page (`tune_dwell_static/`)

The page does no tone maths. It draws the PNGs and the numbers the server returns.

- **Header:** a still selector marking tuned (✓) and selected (●), and an info line
  (ID, time, camera, filter, exposure, note). Also a Selected checkbox, a Save
  button, and an unsaved-changes marker.
- **Images:** left is `render.png` with no query; right is the current tone. They
  sit side by side, fitted to the width.
  - Space blinks the right pane to the left image.
  - `1` toggles 1:1, where both panes scroll together.
  - Hovering either pane shows the row, column and DN from `dn.bin`.
- **Controls:** a curve selector, with the curve's sliders built from
  `/api/curves`, each showing its value. Changing the curve resets its parameters
  to neutral, which is linear. There are black and white number inputs, a
  "1%/99%" reset, and a log-counts checkbox.
- **Histograms:** two canvases.
  - **before:** bars over the DN axis, with the black and white lines and the
    curve drawn between them, scaled 0–1 to the canvas height;
  - **after:** 256 bars.
- **Keys:**
  - A/Z move black up and down, S/X move white up and down. Each step is
    `max(1, round((white − black) / 255))` DN, and ×10 with Shift;
  - Space blinks, `1` toggles zoom, and L toggles log counts;
  - ←/→ go to the previous or next still, asking first if there are unsaved
    changes;
  - Ctrl+S saves.
- **Requests:** every change waits about 120 ms for input to settle, then fetches
  `render.png` and `stats` with one query. Responses to superseded requests are
  dropped.
- **Unsaved:** the tone or the selection differs from what was last loaded or
  saved.

## `src/voyager_flyby/dwell.py`

- **`DwellEntry`** loses `stretch` and gains `tone: Tone = Tone()`. The field order
  becomes `product_id, hold_seconds, zoom, note, colour=(), tone=Tone()`, and the
  tests' positional constructions are updated.
- **`DEFAULT_STRETCH` goes.**
- **A grey entry with `stretch` fails to load,** naming its position and saying its
  look now comes from `data/inputs/dwell_grey_tuning.json` (`inv tune-dwell`).
  Colour entries still refuse both `stretch` and `zoom`.
- **`check(entries, available, filters, tones=None)`:**
  - with `tones=None`, it loads the tuning file itself, so neither export can
    forget it. A bad tuning file raises before anything renders;
  - after filling each colour entry's reference channel, it gives every entry
    `tones.get(product_id, Tone())`. For a colour entry, that is the grey film's
    stand-in.
- **The module docstring** is updated: an entry no longer says how it is drawn.

## `src/voyager_flyby/export.py` and `export_colour.py`

- **`render_dwell_canvas(image, tone, zoom)`** is split in two: `tone.render`,
  then a new `place_dwell(v, zoom)`, which holds the existing zoom-and-paste code
  unchanged. The verification below pushes the tool's own PNG through
  `place_dwell`.
- **The grey film's dwell section:**
  - the caption shows `[<slug>]`;
  - the manifest's `stretch` column carries the slug.
- **`export_colour.dwell_png_name`** for a grey still is
  `dwell_<id>_<slug>[_zoom<z>].png`, so `dwell_<id>_default.png` when untuned.
- **`dwell_still`** draws from `e.tone`. The `stretch` columns of `dwell.csv` and
  `frames.csv` carry the slug, and `"colour"` for a colour still, as now.

## `src/voyager_flyby/triage.py`

`STRETCH_BY_NAME` goes; the dwell section was its only user. The five stretches
and the `STRETCHES` table stay for the review sheets.

## `src/voyager_flyby/config.py`

- `DWELL_GREY_TUNING_JSON = REPO_ROOT / "data/inputs/dwell_grey_tuning.json"`
- `TUNE_DWELL_PORT = 5058`
- `TONE_SATURATED_DN = 32767`

No stage reaches these, so no stage is dirtied. Check with `configscan` during the
build.

## `tasks.py`

**`inv tune-dwell [--port N]`** runs its dependency (`_run_stage("ingest")`, which
takes seconds when nothing is pending). It then serves the tool at
`http://127.0.0.1:<port>/` until Ctrl-C. It doesn't open a browser. Its docstring
says what it reads and writes (the two files in `data/inputs/`).

## `data/inputs/`

- **`dwell_grey_tuning.json` (new):** the 38 stills in time order, all untuned.
  Notes go on:
  - the two guessed IDs ("given as C3493940, which is not in the archive");
  - the five 11-09/11-10 frames ("before the dwell window: KI-19 if selected").
- **`dwell_sequence.json`:** only the `description` changes. A grey still names
  one frame, and its look comes from `dwell_grey_tuning.json`. The three colour
  entries are untouched.

## Tests

- **New `test_tone.py`:**
  - `Tone()` renders as linear between `percentile_thresholds`;
  - every curve at its neutral values equals linear;
  - each curve rises monotonically and runs 0→1, across a grid of parameters
    within range;
  - known values for power and the S-curve (symmetric about 0.5 at c = 0.5);
  - the bump's slope peaks at its centre;
  - `hist_blend` at 1 flattens a smooth synthetic histogram;
  - adding saturated or missing pixels doesn't change the blend curve or the
    histograms, and they render 255 and 0;
  - each `validate` refusal;
  - slugs are stable, order-free, and change with any setting;
  - the tuning file round-trips;
  - the checked-in tuning file loads, holds 38 stills with no duplicates, and
    every one is a `dwell_candidate`.
- **New `test_tune_dwell.py`:**
  - selecting inserts in chronological place among grey and colour entries
    (colour dated by its reference channel);
  - a still later than everything is appended;
  - selecting a benched entry re-enables it;
  - deselecting removes the entry;
  - all other entries are unchanged, and the checked-in play list round-trips
    byte for byte;
  - an invalid result (a non-candidate) is refused and nothing is written;
  - `save` re-reads the files, so an edit made after the tool loaded survives.
- **New `test_tune_dwell_server.py`** (Flask test client, synthetic frames, temp
  files):
  - `/api/stills` and `/api/still`;
  - `render.png` decodes to exactly `tone.render` of the same tone;
  - `stats` matches `tone.histograms`;
  - `dn.bin` round-trips the pickle;
  - save writes both files;
  - a bad tone gets a 400 and both files are unchanged.
- **`test_dwell.py` and `test_export.py` updates:**
  - a grey entry with `stretch` is refused;
  - `check` attaches the tuning to grey entries and to the stand-in's reference
    channel, defaulting to `Tone()`;
  - PNG names carry the slug;
  - the manifest's `stretch` column carries the slug;
  - the stretch-name tests go.
- **The path test:** for a synthetic frame and a non-trivial tone, decode the
  server's `render.png`, put it through `place_dwell`, and compare with
  `render_dwell_canvas`; they must be identical. This is the tool's picture
  entering the film's own placement code.

## Verification

1. `inv lint` and `inv test`. `node --check` on `app.js`.
2. **Every still renders.** A scratch script runs `create_app` against the real
   database and pickles, with temp copies of both input files. For all 38 stills
   it calls `render.png`, `stats` and `dn.bin` at the default and at one
   non-trivial tone per curve. It reports the slowest round trip; the target is
   under 0.3 s.
3. **The deliverable, on the real film path.** In the same script:
   - save a non-trivial tone for `C3492756` through the save route, and select
     it;
   - with `config.DWELL_SEQUENCE_JSON` and `DWELL_GREY_TUNING_JSON` pointed
     in-process at those temp copies, run `export_colour.run_colour_export` for
     11-11 → 11-16 (about 2 min; turn 45 took 1 min 37 s), writing under
     `scratch/`;
   - check that `frames/dwell_C3492756_<slug>.png`, above the caption band, equals
     the tool's `render.png` put through `place_dwell` and the film's resize to
     `COLOUR_CANVAS_PX`. Any difference is reported with its size and position,
     not tolerated;
   - check that the run's `frames.csv` holds that still's dwell rows in its
     chronological place.

   No repo file is touched by this.
4. **The real task starts.** Run `inv tune-dwell`, fetch `/` and `/api/stills`
   with curl, and stop it. The page's interaction (keys, sliders, blink, zoom,
   drawing) is not exercised by me: there is no browser here. Bryce checks it, and
   the results say so.
5. **The film is otherwise unchanged.** `git diff` shows `dwell_sequence.json`
   changing only in `description`. No grey still is selected at the end of the
   turn, so no film render is needed. Steps 1 and 3 cover the changed code paths.

## Docs

- **`SPEC.md`:**
  - *The dwell section*: a grey entry has no `stretch`; it is drawn from the
    tuning file, and untuned means linear 1%/99%. The stand-in uses its reference
    channel's tuning;
  - a new section, *Grey dwell still tuning (`inv tune-dwell`)*: the tool, the
    tuning file, selection through the play list, and the five curves with their
    formulas and parameter ranges;
  - *Colour film → Dwell stills*: PNG names carry the slug;
  - the file layout (the new modules and the new input file), the config keys,
    and the task list.
- **`KNOWN_ISSUES.md`:**
  - `KI-78`: the stand-in is drawn with its reference channel's tuning, or linear
    1%/99%, no longer `equalized`;
  - `KI-19`: the menu includes five frames from before the window;
  - new entries, unless the build settles them:
    - two menu IDs are guesses for IDs not in the archive (compromise);
    - the page's interaction has no automated tests, and only its API does
      (limitation);
    - the tool rewrites `dwell_sequence.json` in its one-entry-per-line layout,
      so other hand formatting is normalised on save (compromise).
