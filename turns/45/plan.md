# Turn 45 — plan

## Shape

There is no new stage, table or task. The change is in the dwell list
(`dwell.py`), the two exports that read it, and the checked-in sequence file. A
colour still is composed at render time by `dwell_runs.compose_still`, the same
function that made the PNGs Bryce picked from.

## `src/voyager_flyby/dwell.py`

- **`DwellEntry` gains `colour: tuple[str, ...] = ()`**: a colour still's frames,
  empty for a grey still. For a colour entry, `product_id` is its reference
  channel. It is defaulted last, so existing positional constructions in the
  tests keep working.
  - A property `frames` gives `colour or (product_id,)`, meaning every frame the
    entry uses.
- **`load_sequence`** parses either kind, in file order:
  - An entry must have exactly one of `product_id` or `colour`, or loading
    raises with the entry's position.
  - `stretch` or `zoom` on a colour entry is an error. They would otherwise be
    silently ignored.
- **`REFERENCE_FILTERS = ("GREEN", "ORANGE")`** and `reference_filter(names)`
  give the rule `compose_still` already uses, in one place. `dwell_runs` imports
  it instead of keeping its own copy.
- **`check(entries, available, filters) -> (entries, problems)`** replaces the
  exports' call to `validate`. It validates the entries, then fills in each colour
  entry's `product_id` with its reference channel, so no caller ever sees an
  unfilled entry. `validate` adds the colour rules:
  - every frame is a `dwell_candidate`;
  - every frame has a colour filter (ORANGE/GREEN/BLUE/VIOLET, not CLEAR or CH4);
  - no filter repeats;
  - the set has GREEN or ORANGE, and BLUE or VIOLET.

  "Listed more than once" now compares whole entries: the same grey frame twice,
  or the same colour set twice. A frame that appears in a colour still and also
  as a grey still is allowed.
- **`sort_chronologically` is deleted.** The section plays in file order.

## `src/voyager_flyby/export_colour.py`

- **Dwell stills move to the front.** The run loads and checks the sequence right
  after reading the metadata, and renders the stills before pass 1. A still that
  fails now stops the run within seconds, not 35 minutes in. Nothing else in the
  dwell pass depends on passes 1–2. The module docstring's pass list is
  renumbered.
- **A colour still** comes from `dwell_runs.load_frames(conn, entry.colour)`, then
  `compose_still(frames, load, masks)`. The export stops, naming the entry, if:
  - `compose_still` returns `None`;
  - it dropped any named channel (`dropped`, an uneven sky);
  - it failed to align any named channel (`unaligned`).

  The film shows exactly the channels the entry names; if one can't be used,
  Bryce edits the entry. The caption is `caption_text(t, dist, speed, "dwell still")`
  with the reference channel's time and telemetry, plus the stale banner suffix
  as on every other frame.
- **Still file names carry what decides their pixels**, so a resumed run never
  reuses a still whose entry has changed:
  - colour: `frames/dwell_colour_<id>_<id>_<id>.png`;
  - grey: `frames/dwell_<id>_<stretch>.png`.

  Hold time is not in the name because it doesn't change the picture.
- **`dwell.csv`** gets one row per rendered still: file, kind, frames,
  reference, hold, and for a colour still the composer's record (channels and each
  channel's ECC correction). It is appended as stills render, like `groups.csv`.
- **The sequence pass** emits entries in list order, with no sort. A colour
  still's `frames.csv` rows have the reference channel as `product_id` and
  `stretch = "colour"`.

## `src/voyager_flyby/export.py` (the grey film)

- `run_export` calls `dwell.check` with the filters from the `image_metadata`
  rows it already reads, and drops its `sort_chronologically` call.
- After `check`, a colour entry's `product_id` is its reference channel, and its
  `stretch` is the default (`equalized`), because colour entries can't name one.
  So `_render_dwell_section` draws the stand-in unchanged. The pickle check
  already covers `product_id`.

## `tasks.py`

- `dwell-options` and `dwell-runs` mark as "selected" every frame an entry uses
  (`e.frames`), so the channels of a chosen colour still show as selected.
- Docstrings: `export-colour` no longer says "dwell stills in time order".

## `data/inputs/dwell_sequence.json`

The file is rewritten by hand, one entry per line:

```json
{
  "description": "The dwell section: the stills that play, in the order listed, where the timelapse stops (config.DWELL_WINDOW_START to DWELL_WINDOW_END). A colour still names its frames, \"colour\": [product ids], and is composed as `inv dwell-runs` composes it. A grey still names one frame, \"product_id\", drawn with a \"stretch\" (pipeline|wide|asinh|flat|equalized; default equalized) and an optional \"zoom\". Every frame must be flagged dwell_candidate in image_quality_labels.json. On either kind: hold_seconds (default config.DWELL_HOLD_SECONDS), note, and enabled (false benches an entry without deleting it).",
  "sequence": [
    {"colour": ["C3492832_GEOMED", "C3492836_GEOMED", "C3492840_GEOMED"], "hold_seconds": 10, "note": "run 09, 1980-11-12 11:22-11:29, violet green orange"},
    {"colour": ["C3493654_GEOMED", "C3493701_GEOMED"], "hold_seconds": 10, "note": "run 11, 1980-11-12 18:02-18:07, violet green"},
    {"colour": ["C3497436_GEOMED", "C3497443_GEOMED", "C3497450_GEOMED"], "hold_seconds": 10, "note": "run 22, 1980-11-14 00:11-00:22, blue violet orange"}
  ]
}
```

## Tests

- **`test_dwell.py`:**
  - The two sort tests become one: entries load in file order, whatever their
    times.
  - New tests:
    - a colour entry parses;
    - an entry with both or neither of `product_id` / `colour` is rejected;
    - `stretch` or `zoom` on a colour entry is rejected;
    - each colour rule in `validate`;
    - `check` sets the reference to GREEN, else ORANGE;
    - duplicates compare whole entries.
  - The checked-in-file tests cover colour frames: every frame is a candidate,
    and every colour entry passes `validate`.
- **`test_export.py` (grey film):** two entries listed against capture order play
  in file order (manifest). A colour entry renders as its reference channel with
  `equalized`.
- **The colour film's still pass** is factored as a function
  (`export_colour.dwell_still(entry, ...) -> (bgr, record)`), so it can be tested
  without a full export, with `compose_still` monkeypatched. It must raise when
  the composer returns `None`, drops a channel, or fails to align one.
- **`test_dwell_runs.py`:** unchanged apart from the shared reference rule.

## Verification: the path, not just the data

1. `inv lint` and `inv test`.
2. **A full-resolution check on the real frames.** Run `inv export-colour --since
   1980-11-11 --until 1980-11-16`, which keeps frames on both sides of the window,
   so the dwell section is spliced in. Then check:
   - `frames.csv` has 3 × 100 dwell rows (10 s at 10 fps), in file order,
     between the last frame before the window and the first after it;
   - each of the three stills in `images/` matches its picked PNG in
     `output/color_picked/` above the caption band. If they differ at all (the
     database was re-copied from adam on Dec 2 after those PNGs were made), report
     the largest difference and where it is, rather than tolerating it silently.
3. **The deliverable: a low-res preview of the whole film.** It uses the turn-43
   method: a scratch script sets `COLOUR_CANVAS_PX = 500` in-process and writes
   under `output/preview_lowres_turn45/`. It takes about 15–20 min at 0.5 s per
   group. Done means `video.mp4` exists and `frames.csv` shows the dwell rows,
   not that the launcher returned.

## Docs

- **`SPEC.md`:**
  - *The dwell section*: file order, the two entry kinds, the grey film's
    stand-in, the current three stills (replacing the random-five text).
  - *Colour film → Dwell stills*: composed in colour, rendered first, stops on
    failure, file names, `dwell.csv`.
  - *Dwell runs*: its stills can now be named in the sequence.
  - The task list wording.
- **`KNOWN_ISSUES.md`:**
  - `KI-19`: reworded. The section plays in file order, so it is chronological
    only if the file is. The three current stills all lie inside the window.
  - `KI-20`: closed.
  - `KI-77`: the three chosen sets were accepted by eye. It stays open for the
    sets that make no still.
  - **New `KI-78`**: the grey film shows a colour dwell still as one grey channel
    (a deliberate stand-in).
