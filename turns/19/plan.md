# Turn 19 — implementation plan: no holding, 1:1, global search

Delta: `turns/19/brief.md`. Read §3 of it first — the two changes it describes
cancel each other unless agreement changes job, and that is the substance of this
build.

**Written assuming brief Q1 = (c)** (a last-resort hold at a near-zero
threshold), Q2–Q5 = yes. §9 says exactly what changes if Q1 comes back (a).


## 1. What the loop becomes

Per frame, in the rendered order, sequentially as now:

```
1.  break?  centering changed, or the dwell window   -> seed: offset = 0
2.  otherwise:
      cut both patches at 1 canvas px per working px, about the CHAINED centre
      normalise, mask, taper by validity                  (no global Hann)
      global phase correlation, no search bound
      take the top-K separated peaks
      score each by correlation coefficient; keep the best
      offset = previous_offset - chosen_shift
3.  drag toward the centre of gravity                      (unchanged)
4.  store
```

Gone from the current loop: the gap test, the agreement gate as a *refusal*, the
blind-frame counter, the reseed, and `status = 'held' | 'reseeded'`. Retained
unchanged: the chain arithmetic, the drag, sub-pixel refinement, resumability,
and the export's `center_row + COALESCE(register.drow, 0)` integration.


## 2. `register.py`

**New — the selector.** Replaces `correlate`'s bounded search as the live path:

```python
def candidate_peaks(a, b, count, separation) -> list[tuple[float, float]]
def select_shift(a, b) -> PairShift      # peaks, scored by agreement, best wins
```

`candidate_peaks` builds the full phase-correlation surface, then repeatedly
takes the global maximum and blanks a `separation`-wide box about it, so the
candidates are distinct peaks rather than the shoulders of one. Sub-pixel
refinement is applied to each candidate from the *unblanked* surface.

`select_shift` scores every candidate with `agreement` and returns the best. Two
details that are cost, not correctness:

- **score on a 4:1 box-downsample of the patches.** A correlation coefficient
  over 4M pixels costs ~50 ms and there are K of them per pair. Downsampling
  makes selection ~16× cheaper. *Verify the ranking is preserved* — recompute
  the winner's agreement at full resolution for storage, and check on a sample
  that the downsampled ranking picks the same candidate as the full-resolution
  one. If it does not, the downsample goes.
- use `rfft2`/`irfft2` rather than `fft2`; the inputs are real.

**Changed — `prepare_working`.** Drop the global Hann; keep the blurred-validity
taper (brief Q5). The taper is the part measured to defeat the zero-padding lock;
the Hann only ever handled the patch crop boundary, which barely exists once the
array holds the whole frame, and it suppresses exactly the frame-edge Saturn the
global search exists to find. **Where the array does crop the source** (zoom > 2)
the array border must be marked invalid so the taper still reaches it — otherwise
dropping the Hann reintroduces a hard edge.

**Changed — `working_patch`.** Adaptive array size, chosen per *pair* from the
larger of the two zooms so both patches share a shape:

```python
def work_size(zoom_a, zoom_b) -> int   # 1024 if max(zoom) <= 1 else 2048
```

**Deleted**, all identified as dead or superseded in
`turns/18/how_this_works.md` §4 and confirmed against the files:

| symbol | why |
|---|---|
| `smooth_correction` | turn 17's high-pass; referenced nowhere |
| `prepare` | called by tests only; `prepare_working` is the live path |
| `PairShift.peak` | populated, never read for any decision — and brief §3 is one more demonstration that peak height is not information |
| `correlate`'s `max_shift` | the bound is what change (3) removes |

Deleting `prepare` means rewriting the three tests that call it
(`tests/test_register.py` lines 43, 114, 128–135) against `prepare_working`. They
are the zero-padding-lock regression tests and they must survive the move.


## 3. `stages/register.py`

Break rule, replacing `chain_breaks`:

```python
def chain_breaks(a, b) -> str | None:
    # the dwell window, where the video is cut anyway
    # a change of `centering` -- the two frames are positioned by different
    #   rules, so their content does not correspond by construction (10 pairs)
```

`centering` must be added to the rows `frames()` builds; it is already in
`saturn_centered_scaled` and the query there reads that table directly.

The gap test and the blind/reseed block go. `status` becomes `seeded | chained`
(plus `unmatched` under Q1(c)).


## 4. Config

```python
REGISTER_CANVAS_PER_WORK_PX = 1.0     # was 4.0
REGISTER_WORK_PX_LOW        = 1024    # covers a whole frame at zoom <= 1
REGISTER_WORK_PX_HIGH       = 2048    # covers the whole 2000 px canvas
REGISTER_CANDIDATE_PEAKS    = 10
REGISTER_PEAK_SEPARATION_PX = 48
REGISTER_AGREEMENT_DOWNSAMPLE = 4
REGISTER_MIN_AGREEMENT      = 0.10    # last resort only; was 0.25 as a gate
```

Deleted: `REGISTER_WORK_PX`, `REGISTER_MAX_SEARCH_WORK_PX`,
`REGISTER_MAX_BLIND_FRAMES`, `REGISTER_MAX_GAP_MINUTES`.

`REGISTER_MIN_VALID_PX = 3000` was an absolute count against a 320² array (2.9%);
it becomes a **fraction** so it means the same thing at 1024² and 2048².

Every value carries the measurement it came from in a comment beside it, per the
convention `NORMALIZE_PEDESTAL_FLOOR_DN` set.


## 5. Schema

Dropped and recreated — no migrations, per `SPEC.md`.

```
register(product_id PK,
         drow, dcol,                 -- applied, source px; what the export adds
         canvas_drow, canvas_dcol,   -- the running offset, canvas px
         shift_drow, shift_dcol,     -- this frame's chosen step, canvas px
         agreement,                  -- correlation coefficient at the chosen shift
         candidate_rank,             -- which peak won: 0 = the global maximum
         zoom_used, work_px,
         chain_id, status)           -- seeded | chained | unmatched
```

`candidate_rank` is new and is the diagnostic this design needs: "how often does
the strongest peak lose to a later one?" is the question that says whether the
selector is doing work or is decoration. `blind_frames` is gone.


## 6. Tests (`tests/test_register.py`)

Kept, moved onto `prepare_working`:

- a stationary high-contrast border does not capture the answer — the measured
  trap, and now **more** load-bearing because the Hann is gone. Add the zoom < 1
  case explicitly, where the frame boundary sits inside the array;
- the sign convention (`test_the_sign_convention_is_what_the_stage_assumes`);
- brightness-proofing: one frame ×3 with a −200 pedestal returns the same shift;
- the drag's half-life;
- resumability across a kill, with the pickles deleted between runs.

New:

- **the selector prefers a true match at a weaker peak.** Build a pair whose
  global phase maximum is a fabricated artifact and whose true shift is the
  second peak; assert `select_shift` returns the true one and reports
  `candidate_rank > 0`. Without this test the selector could silently degrade to
  "take the global maximum" and every number would still look plausible;
- a large true shift (≥ 300 canvas px) is recovered, which the old bound could
  not express;
- `work_size` picks the same array for both frames of a pair.

Removed: everything asserting hold / reseed / gap behaviour.


## 7. Verification, in order

**Before the sweep**, on ~60 pairs, extending `scratch/probe19*.py`:

1. the downsampled agreement ranking picks the same candidate as the
   full-resolution ranking (§2). If not, drop the downsample and accept the cost;
2. `candidate_rank` distribution — how often the global maximum loses.

**After the sweep:**

3. census by status; `agreement` distribution against today's (median 0.841
   chained / 0.058 held);
4. **frame-to-frame change in the applied correction**, which is what predicts
   smoothness — turn 17's was a median of 11.9 canvas px, i.e. it injected motion
   of the same order as the jitter it removed. Turn 18's number for the same
   quantity should be computed from the existing table as the baseline before
   overwriting it;
5. distance of the applied offset from SPICE over time — the drag is unchanged,
   so this should not get worse. Today: median 129 canvas px, p90 274, max 626.

**Rendered**, which is the claim:

6. frame-to-frame movement of Saturn per regime against turn 18's rendered
   baseline, measured the same way:

   | segment | turn 15 (no registration) | turn 18 |
   |---|---|---|
   | approach NA | median 11.3, p90 41.9 | median 4.4, p90 36.3 |
   | mid WA | median 25.1 | median 30.3 |
   | departure NA | median 13.9, p90 32.6 | median 3.1, p90 6.0 |

   The mid-WA segment is the one that is currently *worse* than no registration
   at all, and it is where 27.5% of frames are held, so it is the segment this
   turn should move most;
7. watch it.

**Baseline first.** Copy the current `register` table aside before dropping it,
so 4–6 are comparisons rather than assertions.


## 8. Documentation

`SPEC.md`'s *Frame-to-frame registration* section still describes **turn 17** —
runs, integrate-then-high-pass, "10,645 of 14,468 frames corrected across 1,956
runs". None of that has been true since turn 18. It is rewritten as part of this
build, for what actually ships, not patched.

`KNOWN_ISSUES.md`:

- **`KI-5` is wrong in a way that has now cost two turns.** "~11 px
  frame-to-frame" is a median; the measured distribution is p90 40.6, max 80.9.
  Correct the entry;
- `KI-18` — the reseau warning is now unconfirmed at 1:1 as well as at 4:1
  (brief §4.6);
- `KI-7` — the degraded-pointing window is now a deliberate chain break rather
  than something registration was going to rescue (turn 17 Q7). Record that;
- a new entry for whatever Q1's residual turns out to be: the frames where no
  shift matches at all, how many there are, and what is done with them.


## 9. If Q1 comes back as (a) — apply the shift regardless

Delete `REGISTER_MIN_AGREEMENT` and the `unmatched` status; `select_shift`'s
result is always applied. Nothing else in this plan changes.

The consequence to expect, so it is not a surprise: single-frame lurches of a few
hundred canvas pixels on ~2% of frames, each bled off by the drag over about
3.3 s of video. If those are visible, the options are a shorter drag half-life
(which fights the bias `KI-6` describes) or reinstating (c).


## 10. Risks

- **The selector is only as good as its candidate list.** On 1 of 14 good pairs
  the true peak was not among the top 10 and agreement fell 0.53 → 0.37.
  `REGISTER_CANDIDATE_PEAKS` and `REGISTER_PEAK_SEPARATION_PX` are the dials;
  each retune costs a 90-minute sweep, so §7's step 2 exists to set them once
  from a sample rather than by re-running the archive.
- **Large-shift ambiguity has no gate behind it any more.** One rescued pair
  scores 0.53 at −730 canvas px (brief §4.2). A ring system aligning with itself
  one ring over would look exactly like that. `candidate_rank` and the stored
  shift make it findable after the fact; nothing prevents it.
- **Dropping the Hann is the one change that could reintroduce a measured
  failure.** The zero-padding lock is the trap that defeated the first attempt at
  this whole item. The border-does-not-capture-the-answer test is what stands
  between us and it, which is why §6 adds the zoom < 1 case rather than trusting
  the existing one.
- **~90 minutes per sweep** means a wrong dial costs an afternoon, not a coffee.


## 11. What actually happened (recorded after the build)

Three things the plan did not anticipate:

- **`KI-31`.** `agreement` rolled the wrong way and had done since turn 18, so
  every pair was scored at twice the wrong offset. Most of turn 18's 647
  "weak agreement" holds were an artifact of it. Found only because §6's new
  selector test needed a fixture with a *known* answer at a *large* shift.
- **`REGISTER_PEAK_SEPARATION_PX` was set to 48 and had to become 8.** Each
  candidate blanks a box about itself, and the true peak usually sits near the
  artifact it competes with — turn 17's own measured zero-lock had them 41 px
  apart, so the first value would have deleted the answer along with the trap.
- **The export had to be made resumable.** A full render is ~35 minutes and this
  machine stops background processes after ~17–20, so every restart began from
  zero and no render could ever finish. `--resume DIR` skips frames already on
  disk. That is scope this plan did not include, and it was the only way to
  deliver the render at all.

The sweep took ~75 minutes, close to the 90 estimated. Results are in `SPEC.md`
§ *Frame-to-frame registration*; the one regression is `KI-32`.
