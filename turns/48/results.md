# Turn 48 results

Built by Claude on 2026-12-17 to `turns/48/brief.md`. Nothing is committed.

## What changed

- **`config.py`:** `DWELL_HOLD_SECONDS` is 4.0 (was 3.0).
- **`data/inputs/dwell_sequence.json`:** `"hold_seconds": 10` removed from the
  three colour entries. Nothing else changed: same 18 entries in the same order.
- **Docs:**
  - `SPEC.md`: the default hold, the `hold_index` example, the section's current
    contents and the output frame count (8,775 + 720 = 9,495 frames, 15:50 at
    10 fps).
  - `KNOWN_ISSUES.md`: `KI-19` is now on screen, accepted for now.

## The section now

18 stills, 4 s each, 72 s, in capture order: 15 grey stills (14 `hist_blend`, one
`linear`) and 3 colour stills. It opens with `C3483201` (11-09, `KI-19`). Two
frames play twice, back to back: `C3492832` as a grey still just before the run
09 colour still that uses it, and `C3493701` just after run 11.

## Verification

- `inv test`: 763 passed.
- A real `run_colour_export` for 11-11 → 11-16, with the committed files
  (`scratch/turn48_verify/`, no encode), took 246 s. In `frames.csv`:
  - the 18 stills play in the order above, each for exactly 40 frames (4 s at
    10 fps): 720 dwell frames in all;
  - every grey still's `stretch` column carries its tuning's slug, and the three
    colour stills read `colour`.

## The full render

`inv export-colour` → `output/export_colour_20261217_122544/video.mp4`
(1000 × 1000, 10 fps, 2,494 frames = 4:09, 16.7 MB; no stale inputs). It took
about 91 minutes, against the ~35 the task's docstring quotes: the colour groups
ran at 2.5–2.7 s each. `frames.csv`: 1,524 colour, 250 CLEAR and 720 dwell frames.
The dwell section is frames 1159–1878 (1:56–3:08), contiguous, between the
11-11 20:12 and 11-15 16:16 video frames, with the 18 stills in order at 40
frames each. Four frames pulled from the encoded video (11-09 grey, 11-12 10:46
grey, the 11-12 colour and 11-14 colour stills) show the expected pictures and
captions.
