# Turn 10 — Drop the per-filter split, drop the rare filters

<!--
Delta for this turn. System description lives in /SPEC.md; issue catalog in
/KNOWN_ISSUES.md. Written by the assistant at the operator's instruction rather
than by the operator, and built in the same session.
-->

## 1. Goal

Two subtractions, both from the export:

1. **Stop producing per-filter videos.** The `--filter` flag and the one-video-
   per-filter output it enables go away.
2. **Stop using the SODIUM, CH4_U and CH4_JS frames at all.** They leave the
   export set entirely, in every recipe.

Done means: `inv export` has no `--filter`, and its frame list is 9,260 rather
than 9,523.

## 2. Why

The split-filter renders were made in the undocumented window before
`turns/9_missing` and judged not much use — nine videos of the same flyby, each
too sparse in time to read as motion, and none of them a step toward colour.
Keeping the flag costs a parameter on two functions and an invite to make more
of them.

The three rare filters are wide-angle-only oddities: a designed methane/sodium
photometry campaign of 21 alternating pairs, plus CH4_JS riding along inside
routine colour sequences (`turns/8/rare_filters.md`). They are scientifically
the most interesting frames in the set and visually the least — narrow passbands
with long exposures, contributing brightness steps that the normalizer has no
way to reconcile with their neighbours.

## 3. What changes

```python
EXPORT_EXCLUDED_FILTERS = ("SODIUM", "CH4_U", "CH4_JS")
```

The export drops any frame whose `filter_name` is in that tuple, alongside the
existing camera-by-date rule. `--filter` and its plumbing are deleted.

Nothing upstream changes: QC still marks these frames `is_used = 1`, the stages
still compute geometry and placement for them, and their rows stay in the
database. This is an **export selection** decision, like the camera-by-date
rule, and it stays reversible by editing one tuple.

## 4. Measured cost

Measured on the current export set before making the change:

| | |
|---|---|
| frames | 9,523 → **9,260** (263 dropped) |
| camera | all 263 are wide-angle, as expected — these filters are WA-only |
| span | 1980-10-29 00:34 → 1980-11-16 18:17 |
| the five largest gaps in the sequence | **unchanged**, including the 4,278-minute maximum |
| median frame-to-frame gap | 5.6 min → **5.6 min** |
| p90 frame-to-frame gap | 24.0 min → **39.2 min** |
| largest gap the exclusion widens | 7.7 h, 1980-11-07 00:06 → 07:45 |

So the exclusion costs cadence, not continuity: no new hole competes with the
holes the dataset already has, but the wide-angle stretch thins out. Almost all
of that is CH4_JS (221 of the 263 frames) — the two 21-frame campaign filters
cost nothing measurable, because their frames alternate ten minutes apart inside
a stretch that has other coverage.

**If the thinning reads badly, re-including CH4_JS alone is a one-tuple edit.**
That is the reason for a config list rather than a hard-coded rule.

## 5. Decisions already made

- **Exclusion at the export, not at QC.** `is_used` means "Saturn, not hand-
  flagged bad"; which filters make a nice video is a different question and
  belongs where the camera-by-date rule already lives. Doing it in QC would
  cascade-dirty every downstream stage for an aesthetic choice.
- **An explicit list, not a `CH4_*` prefix match.** Three names, greppable, and
  a fourth methane filter appearing later should be a deliberate decision rather
  than an accident of matching.
- **The existing per-filter renders in `output/` are left alone.** They are
  gitignored artifacts; deleting them is the operator's call.
- **No re-render this turn**, by instruction.

## 6. Known issues touched

| ID | Disposition | Notes |
|----|-------------|-------|
| KI-13 | Narrowed slightly | 5 of the 73 passthrough frames are CH4_JS, so 68 now reach the video |
| — | New | `KI-15` for the cadence cost above |

## 7. Non-goals

- Re-rendering the video.
- Combining filters into colour, or any other use of the excluded frames.
- Temporal re-spacing, which is the real fix for uneven cadence and is its own
  turn (`where_to_go_next.md`).
- Normalization, still the next substantive turn.
- Anything about centring, scaling, rotation or camera selection.

## 8. Done when

- `EXPORT_EXCLUDED_FILTERS` exists in `config.py` and the export honours it.
- `select_frames` returns 9,260 frames against the live DB, and none of them is
  SODIUM, CH4_U or CH4_JS.
- `inv export` has no `--filter`; `run_export` and `select_frames` have no
  `filter_name` parameter.
- Tests cover the exclusion (including that a NULL `filter_name` is kept).
- `uv run inv test` and `inv lint` pass; `SPEC.md` and `KNOWN_ISSUES.md`
  updated.
