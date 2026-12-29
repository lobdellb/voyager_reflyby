# Turn 13 — exclude the missing-data pedestal from the brightness scaling

**Source of this delta.** There is no `brief.md` for this turn. The intent came
from the user in conversation on 2026-08-25, after the second artifact batch was
diagnosed: *"rather than classify the regions of the image on every image, which
we tried to do without great success, exclude the negative pedestal from
brightness scaling calculations. As such the image shouldn't look fubar and the
negative pedestal area will remain black."*

The evidence and the measured effect are already written up in
`turns/12/artifact_catalog.md` §5, which is the thing to read first. This file is
only how it gets built.

**Closes the brightness half of `KI-25` and of `KI-27`.** Does *not* close either
issue outright — see §7.


## 1. What is actually wrong

Four artifact classes are now diagnosed (`artifact_catalog.md` §1, §3, §4) and
they damage the film through **one shared mechanism**, not four:

> A region of the frame is built from data that never reached the camera's
> output — either lost in the downlink (`KI-25`) or never read off the vidicon
> (`KI-27`). Calibration subtracts a dark-current frame from those zeros, so the
> region carries a **large negative pedestal**, 40–500 DN below sky. It is then
> the darkest thing in the frame by a wide margin, so `normalize`'s `p01` lands
> *inside it*, and every other pixel in the frame is relevelled against a
> threshold that describes an absent region.

Measured consequence: the sky renders at 40–243/255 instead of 0–11/255. Since
affected and clean frames interleave, it also flickers frame to frame — the same
visible defect as `KI-22`, from a different cause.

**The visible bar or box is the lesser harm.** One bad region relevelling all
4,000,000 other pixels is the larger one, and it is the one this turn fixes.


## 2. Why this shape of fix

The obvious alternative — locate the bad region per frame, then mask it — was
tried and abandoned: `bands.py` misclassifies in both directions and the user
elected to hand-sort rather than keep tuning it (`KI-26`). That decision is not
being reopened.

It does not need to be. **The pedestal does not have to be located to be
excluded.** Calibration removes the dark current, so a healthy sky sits within a
few DN of zero and nothing real in a Saturn frame sits hundreds of DN below it.
So an absolute floor separates "absent data" from "scene" without knowing where
either one is. This is the same argument that already makes `bands.py` use an
absolute rather than a relative threshold — applied where it pays, at the
percentile, instead of at a classifier.

Three properties make it worth preferring, and each is checked in §6:

- **No classifier**, so `KI-26` is off the critical path.
- **No label**, so the three frames whose `EDIT_MODE_ID` is wrong (`KI-28`) are
  handled like any other.
- **One-sided.** Measured on 400 random healthy frames it never makes a frame
  *brighter*: p95 of Δ(sky level) is 0.00. A fix that can only darken cannot
  wash out a frame that was fine.


## 3. Where it goes

`normalize` computes the two thresholds the whole pipeline stretches by, so the
change belongs there and nowhere else. Nothing about the render path, the
placement, the geometry or the schedule moves.

New pure-numpy module `src/voyager_flyby/stretch.py` — numpy only, no DB, no
Pillow, no SPICE, matching `spice_geom.py` and `scale_schedule.py`, so it
unit-tests without fixtures:

```python
def border_roi(image, margin=None) -> np.ndarray
def percentile_thresholds(image) -> tuple[float, float]
```

`percentile_thresholds` takes the ROI, drops pixels at or below
`NORMALIZE_PEDESTAL_FLOOR_DN`, and takes `NORMALIZE_PERCENTILES` over what is
left.

It exists as its own module because **two call sites need identical behaviour
and must not drift**: `stages/normalize.py` (which writes `histogram_norm`) and
`triage.stretch_pipeline` (whose entire job is to show "what the export does
today"). Those two already carry duplicate ROI helpers — `normalize.border_roi`
and `triage.roi` — which is the drift this avoids repeating. Both keep their
existing names and delegate.

New config, in `config.py` with everything else tunable:

```python
NORMALIZE_PEDESTAL_FLOOR_DN = -40.0   # below this is absent data, not scene
NORMALIZE_MIN_ROI_FRACTION  = 0.05    # below this, the floor is not applied
```

`-40.0` is chosen from the measured separation, not tuned to taste: healthy sky
medians sit within a few DN of zero and measured pedestals run −42 to −512
(p10/p50/p90 = −253/−103/−42). It is a config dial precisely because that gap is
an empirical claim about this dataset.


## 4. The degenerate case, and why it needs a fallback

If a frame is *mostly* pedestal, the floor leaves too few pixels for a
percentile to mean anything. Two real populations do this:

- the 25 `dc_offset` frames, whose whole frame sits below zero
  (`artifact_catalog.md` §4.4);
- any frame where the read window plus a large dropout leaves little else.

So: if fewer than `NORMALIZE_MIN_ROI_FRACTION` of ROI pixels survive the floor,
**fall back to the unfloored percentiles** — i.e. exactly today's behaviour.
Never return thresholds computed from a handful of pixels, and never fail the
stage. A frame that is genuinely almost all pedestal is a bad frame; that is
`qc`'s question, not the normalizer's, and this turn must not quietly start
answering it.


## 5. Build steps

1. `src/voyager_flyby/stretch.py` — new, pure numpy, as §3.
2. `config.py` — the two new values, with the reasoning above in a comment.
3. `stages/normalize.py` — call `stretch.percentile_thresholds`; keep
   `border_roi` as a delegating alias so nothing importing it breaks.
4. `triage.py` — `roi` and `stretch_pipeline` delegate to `stretch`. Note the
   knock-on: **all five enabled dwell stills use `stretch: "pipeline"`**, so the
   dwell section changes too. That is wanted — the panel and the still are both
   meant to be what the export does — but it must be stated rather than
   discovered.
5. `tests/test_stretch.py` — new, §6.
6. `tests/test_export.py` — one render-path test, §6.
7. `SPEC.md` — *Low-fi histogram normalizer* gains the floor and the fallback;
   *Bad-image triage* notes the `pipeline` panel follows it.
8. `KNOWN_ISSUES.md` — `KI-25` and `KI-27` brightness halves marked, `KI-26`
   marked as no longer blocking. New entry if anything is compromised on the way.
9. `inv mark-dirty normalize && inv normalize` — 14,486 frames, ~25 min (it is
   the same read-every-pickle pass the artifact sweep did). No cascade: nothing
   in the stage graph depends on `normalize`; the export is untracked.
10. Verify on the known-bad frames before spending two hours (§6).
11. `inv export --name saturn_stabilized` — full render for inspection.


## 6. How it gets verified

The two standing lessons in `AGENTS.md` both apply and both have burned this
repo before: verify the edit applied (`KI-10`), and **test the artifact you
actually claim, at the level you claim it** (`KI-22` — every export test
exercised a placement *function*, and a whole render shipped with grey margins).

**Unit** (`tests/test_stretch.py`), synthetic frames with known answers:

- a clean frame — floored thresholds equal unfloored ones exactly;
- a frame with a negative-pedestal band — unfloored `p01` lands inside the band,
  floored `p01` lands at sky;
- a frame with a centred read window (the `KI-27` shape) — same;
- a frame that is almost entirely pedestal — falls back, does not crash, does
  not return a threshold from a handful of pixels;
- one-sidedness as a property: floored `p01 >= ` unfloored `p01` on every case.

**Render path** (`tests/test_export.py`), asserted on the PNG, following
`test_uncovered_canvas_is_black_on_every_render_path`:

- render a frame carrying a pedestal region through `run_export`, and assert
  **the sky renders dark and the pedestal region renders 0**. This is the claim
  the user will be inspecting, so it is the claim the test has to make. It must
  fail against the pre-change thresholds.

**Against the real data**, before the long render — the step that makes the
2.5 hours worth spending rather than a guess:

- re-measure the §5 table on the same ten products and confirm the stored
  thresholds now give the floored numbers;
- confirm on a count, not a sample, that no frame's sky got *brighter*;
- render a short `--since/--until` clip over the longest edited stretch (208
  consecutive frames from output frame 7,554, 1980-12-02) and look at it.


## 7. What this does not do, stated so it is a choice

- **The bars are still visible.** They go from black-against-grey to
  black-against-black, so they nearly vanish in empty sky — but where a bar or
  box crosses Saturn it is still a black slice out of the planet. Filling them
  (`artifact_catalog.md` §1.7 (2), §3.9 (2)) and cropping edited frames to their
  read window (§3.9 (2)) are the cosmetic treatments, both deliberately out of
  scope here. Judge them after watching this render.
- **`KI-25` and `KI-27` stay open.** Only their brightness half is addressed.
- **No frame is added to or removed from the film.** No `qc` verdict changes, no
  hand list is touched, nothing is discarded.
- **This is not future work item 5.** Item 5 replaces the two-number linear
  stretch with something coupled between neighbouring frames. This turn keeps
  the two-number linear stretch and only stops one of the two numbers being
  computed from absent data. It makes item 5 easier to judge — with this out of
  the way, whatever blinkiness remains is either spectral (item 6) or genuinely
  the stretch's fault.
- **`KI-12` is not fixed.** `C3494104` is destroyed by the *upper* threshold
  landing on background, which is a different failure in the same stage and
  wants item 5.
