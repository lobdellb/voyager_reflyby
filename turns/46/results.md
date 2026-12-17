# Turn 46 results

Built by Claude on 2026-12-09 to `turns/46/plan.md`. Nothing is committed.

## What changed

- **`tone.py` (new):** a grey dwell still's look — whole-DN black and white
  points and one global curve (`linear`, `power`, `s_curve`, `bump`,
  `hist_blend`), each exactly linear at its neutral values. It also owns the
  tuning file and `slug`. Both films and the tool render through it.
- **`data/inputs/dwell_grey_tuning.json` (new):** the menu, Bryce's 38 picks in
  capture order, all untuned. Notes on the five captured before the window
  (`KI-19`) and on the two guessed IDs (`KI-79`).
- **`inv tune-dwell` (new):** `tune_dwell.py` (save and selection, Flask-free),
  `tune_dwell_server.py` and `tune_dwell_static/`, at `http://127.0.0.1:5058/`.
- **`dwell.py`:** a grey entry takes no `stretch` (loading refuses one and names
  the tuning file); `check` gives each grey still, and each colour entry's grey
  stand-in, its tuning.
- **`export.py`, `export_colour.py`:** grey stills are drawn by `tone.render`.
  Still file names and the `stretch` column in `frames.csv`/`dwell.csv` carry the
  tuning's slug (`default` when untuned).
- **`triage.py`:** `STRETCH_BY_NAME` removed; the five review stretches stay.
- **`dwell_sequence.json`:** only the description changed.
- **Docs:** `SPEC.md` (the dwell section, a new *Grey dwell still tuning*
  section, colour-film still names, layout, tests, tasks, *Deliberately not
  implemented*) and `KNOWN_ISSUES.md` (`KI-19`, `KI-78` updated; `KI-79`–`KI-81`
  new).

One change beyond the plan: a save refuses a play list with a top-level key
other than `description` and `sequence`, because writing it back would silently
drop the key (`KI-81`).

## Verification

- `inv test`: 763 passed. `inv lint`: ruff clean. The format check flags only
  `tests/test_freshness.py` and `tests/test_register.py`, which this turn did not
  touch (`KI-75`).
- `scratch/turn46_verify.py`, real database and pickles, temp copies of both
  input files:
  - All 38 stills render through the tool's routes, untuned and with one tone per
    curve: 380 `render.png`/`stats` requests, no failures; median 0.048 s,
    slowest 0.08 s (target 0.3 s).
  - `C3492756` saved as `bump-f4affc0b` and selected through the save route. It
    went in first in the play list, before the 11-12 11:22 colour still.
  - `run_colour_export` 11-11 → 11-16 (86 s) rendered
    `dwell_C3492756_bump-f4affc0b.png`. It is identical, pixel for pixel, to the
    tool's PNG put through `place_dwell` and the film's resize everywhere above
    row 972, where the caption starts. In `frames.csv` it holds 30 frames
    (3 s × 10 fps) ahead of the three colour stills.
- The real `inv tune-dwell` served `/`, `app.js`, `style.css`, the menu (38
  stills, 0 tuned, 0 selected) and a render. It was then stopped.
- The checked-in `dwell_sequence.json` and `dwell_grey_tuning.json` are as
  written: untuned, none selected.

**Not exercised:** the page in a browser (keys, sliders, blink, zoom,
histograms, the unsaved-changes guards) — `KI-80`.
