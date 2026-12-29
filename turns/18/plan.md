# Turn 18 — implementation plan: chained registration with a CoG drag

Delta: `turns/18/brief.md`. Replaces the `register` stage built in turn 17;
`voyager_flyby.register`'s numerics are largely reused, its stage is rewritten.


## 1. The loop

One sequential pass over the frames the export will actually render, in time
order. Per frame:

```
1.  resample the source by its own `zoom`      -> output scale, canvas pixels
2.  normalise (median out, robust scale out)   -> brightness-proof
3.  mask, Hann window                          -> see brief §6
4.  correlate against the previous frame       -> shift, agreement
5.  offset = previous_offset + shift           -> the chain
6.  offset += drag_toward(cog) * leak          -> drift control
7.  store offset (canvas px) and its source-px equivalent
```

Step 6 is the whole of drift control. There is no per-run high-pass and no
reset.


## 2. Correlating at output scale

The source is resampled by `saturn_centered_scaled.zoom` before correlation, for
the two reasons in brief §3 — canvas-pixel units, and the camera cut ceasing to
be a break.

**Downsampled for the correlation.** A common working size (`REGISTER_WORK_PX`,
~256) keeps the FFT cheap and costs nothing real: we are measuring a shift of
tens of pixels, not sub-pixel detail, and the parabolic refinement recovers
fractions of a working pixel which scale back up. It also suppresses the reseau
grid for free.

The patch is cut about **the previous frame's corrected centre**, not about
SPICE. That is what keeps Saturn near the patch centre when SPICE is 80 px out,
which turn 17 got wrong: it cut around the prediction, so the prior it was
correcting for was corrupting the measurement.


## 3. The drag

The centre-of-gravity of the frame's brightness is already computed and stored:
`image_cog.cog_row` / `cog_col`. If the export centres on source point `P`, the
CoG lands `(cog - P) * zoom` from the canvas centre, so pulling the CoG to the
centre means pulling `P` toward `cog`.

Exponential, with a **configurable half-life in seconds of video**:

```
alpha = 1 - 2 ** (-1 / (REGISTER_DRAG_HALFLIFE_S * EXPORT_FRAMERATE))
P    += alpha * (cog - P)
```

`REGISTER_DRAG_HALFLIFE_S = 1.0` — about 30 frames at 30 fps. This is the one
number the user named, and it is the dial to turn if the film wanders (shorter)
or if Saturn visibly creeps toward the lit limb (longer).

**The drag runs on every frame**, including frames whose correlation failed. That
is what makes holding a failed frame safe: a held offset is still being pulled,
so it cannot run away.

`KI-6` says the CoG is a poor estimator of Saturn's *centre*. Accepted, per brief
§8: a slow drag turns a biased estimator into a constant small offset, which is
invisible, where a fast one would turn it into jitter.


## 4. Breaks, failures and fallbacks

| situation | what happens |
|---|---|
| dwell window boundary | **break** — start a new chain. The video is cut here anyway. |
| camera change | **no break** — after the zoom the scales match. |
| correlation below `REGISTER_MIN_AGREEMENT` | **hold** the offset; the drag keeps working |
| time gap beyond `REGISTER_MAX_GAP_MINUTES` | **hold** |
| more than `REGISTER_MAX_BLIND_FRAMES` consecutive holds | **fall back to SPICE** and re-seed the chain |
| first frame of a chain | seed from SPICE |

Every decision is stored per frame so "why is this frame placed here?" is a
query, in the same spirit as `pointing_dt_s` and `pointing_offset_radii`.


## 5. Schema

The turn-17 table is dropped and replaced — no migrations, per `SPEC.md`.

```
register(product_id PK,
         drow, dcol,              -- applied, SOURCE px (what the export adds)
         canvas_drow, canvas_dcol,-- the same correction in canvas px
         shift_drow, shift_dcol,  -- this frame's raw correlation vs its predecessor
         agreement, zoom_used,
         chain_id, blind_frames,
         status)                  -- chained | held | reseeded | seeded
```

`drow`/`dcol` are `canvas_d* / zoom`, so **the export needs no change**: it
already adds `register.drow` to `center_row`.


## 6. Resumability

Sequential measurement means checkpointing the chain, not just the results.
Committing every N frames, the resume point is the last committed frame and the
chain state is `(offset, blind_frames, chain_id)` read back from its row. A run
killed part-way resumes from there rather than from the start — turn 17 lost two
ten-minute sweeps to a stage that held everything in memory.


## 7. Verification

**Unit** (`tests/test_register.py`, extending what exists):

- a known shift is recovered at output scale, including across a simulated 7.5×
  camera change where both sides are resampled to a common scale — the property
  brief §3 claims;
- **brightness-proof**: the same pair with one frame scaled ×3 and given a −200
  pedestal returns the same shift. This is the user's stated requirement and it
  needs a test that would fail without the normalisation;
- a stationary high-contrast border does not capture the answer (kept from
  turn 17; it is the measured trap);
- the drag alone, with the correlation stubbed out, moves a centre toward the CoG
  with the configured half-life — assert the *half-life*, not just the direction;
- a held frame keeps its offset and still gets dragged;
- the chain re-seeds after `REGISTER_MAX_BLIND_FRAMES`;
- resumability: run, kill, resume, and get the same answer as an uninterrupted
  run.

**Against the archive**, before rendering:

- census of chained / held / reseeded / seeded;
- the distribution of applied correction in canvas px, and of `agreement`;
- **frame-to-frame change in the applied correction**, which is the number that
  predicts smoothness — turn 17's was a median of 11.9 canvas px, i.e. it was
  injecting motion of the same order as the jitter it removed;
- Saturn's distance from canvas centre over time, to see the drag working and
  confirm it neither wanders nor oscillates.

**Rendered**, which is the claim:

- re-measure frame-to-frame movement per regime against the turn-15 baseline
  (approach p90 68 px, mid-WA median 22 px, departure p90 31 px);
- watch it. Smoothness is the user's call and no statistic substitutes.


## 8. Risks

- **The chain is only as good as its worst stretch.** A run of poor correlations
  accumulates error that the drag removes slowly. The blind-frame limit is the
  guard; if it fires often, the correlation needs work rather than the limit.
- **Correlating across the camera cut is untested.** The wide-angle side is
  magnified ~5× and soft, the narrow-angle side is sharp. The peak should still
  land correctly but agreement will drop. If it does not work, that one pair
  becomes a break and we lose nothing but continuity across the cut.
- **The CoG at high phase.** Saturn is a crescent through much of the departure
  leg and the CoG sits toward the lit limb. Expected to read as a small constant
  offset; if it reads as Saturn sitting off-centre, lengthen the half-life or
  restrict the drag to a masked region.
- **`REGISTER_WORK_PX` too small** would lose real detail and bias the shift.
  Checked by measuring a known shift at several working sizes.


## 9. Documentation

- `SPEC.md`: rewrite the *Frame-to-frame registration* section — it currently
  describes turn 17's residual-and-high-pass design.
- `KNOWN_ISSUES.md`: **correct `KI-5`**, whose "~11 px frame-to-frame" is a
  median that hides a p90 of 40 px and a max of 81, and which is what led turn 17
  astray. Note that `KI-6`'s warning is accepted rather than resolved: the CoG is
  used *because* a slow drag tolerates a biased estimator.
