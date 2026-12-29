# Turn 45 results

Built by Claude on 2026-12-08 to `turns/45/plan.md`. Bryce approved the plan's
four choices: strict channels, stills rendered first, still file names that
include the stretch, and `dwell.csv`. Nothing is committed.

## What changed

- **`dwell.py`:**
  - An entry is a grey still (`product_id`) or a colour still (`colour`).
  - The section plays in file order; `sort_chronologically` is gone.
  - `check` validates the entries and fills in each colour still's reference
    channel.
  - The reference rule lives in one place (`REFERENCE_FILTERS`), which
    `dwell_runs` now uses.
- **`export_colour.py`:**
  - Dwell stills render first.
  - A colour still is composed by `dwell_runs.compose_still`. The run stops if
    the composer skips the set, drops a channel or fails to align one.
  - Still file names carry the frames, stretch and zoom.
  - New output: `dwell.csv`.
- **`export.py`:** the grey film shows a colour still's reference channel with
  `equalized` (`KI-78`), in file order.
- **`tasks.py`:** every channel of a chosen colour still shows as "selected" in
  `dwell-options` and `dwell-runs`.
- **`data/inputs/dwell_sequence.json`:** three colour stills, 10 s each,
  chronological. The 104 disabled entries are dropped; they remain in git
  history.
- **Docs:**
  - `SPEC.md` (the dwell section, the colour film's dwell stills, dwell runs,
    `frames.csv`) is updated.
  - `KNOWN_ISSUES.md`: `KI-19` is reworded (latent), `KI-20` is fixed, `KI-77`
    is accepted for the three stills, and `KI-78` is new.

## Tests

- **Suite:** 699 passed (677 before; 22 new).
- **`inv lint`:** clean, except the two files `KI-75` already names. `ruff
  format` rewrote them during the build and they were reverted.

## Verification on the real frames

**Full resolution, narrowed:** `inv export-colour --since 1980-11-11 --until
1980-11-16` → `output/export_colour_20261208_215530/` (1 min 37 s).

- **Composition:** all three stills composed with every channel. The ECC
  corrections in `dwell.csv` are the same as those in
  `output/dwell-runs/index.csv`.
- **Placement in `frames.csv`:**
  - 300 dwell rows (3 × 100), in file order;
  - preceded by the last colour frame before the window (11-11 20:12);
  - followed by the first after it (11-15 16:16).
- **Pixels:** the numbered film frames, checked at the first and last frame of
  each hold, are **identical** to the PNGs in `output/color_picked/` everywhere
  except rows 972–993. Those rows are the caption, `dwell still` with the green
  (run 09, run 11) or orange (run 22) channel's time, speed and distance. The
  database was re-copied from adam on Dec 2, after those PNGs were made; it
  changed nothing here.

**Low-res preview of the whole film:**
`output/preview_lowres_turn45/export_colour_20261208_215744/video.mp4`
(500 px; `scratch/turn45_lowres_preview.py`, the turn-43 method; about 14 min).

- **Length:** 2,061 frames, 3:26 at 10 fps: 1,522 colour, 239 CLEAR and 300
  dwell. Turn 43's preview had the same 1,522 + 239, with 150 dwell frames
  (5 stills × 3 s).
- **Dwell section:** from 1:55.9 to 2:25.9, in file order, between the same
  neighbours as above.
- **Alignment at 500 px:** the stills are composed at 500 px, not downscaled
  from 1000 px, so ECC runs at that resolution. Its corrections agree with the
  full-size ones to within about 1 preview pixel; the worst is run 11's violet,
  +13.5,−9.5 against +12.4,−10.1 expected. The full-resolution film is the one
  verified identical to the picks.
