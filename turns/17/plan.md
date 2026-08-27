# Turn 17 — implementation plan: frame-to-frame registration

Delta: `turns/17/brief.md`. Read §8 of it first — the measurements there rule out
the obvious implementation.


## 1. The one design decision the brief did not make

The brief settled *what* to measure. It did not settle how a sequence of
**pairwise** shifts becomes a **per-frame** correction, and that choice decides
whether this works at all.

- **Chaining** — integrate the pairwise shifts to get each frame's offset.
  Accumulates drift without bound. This is what the previous attempt did, and
  the CoG re-centring existed to fight the drift (`brief` §3).
- **Absolute** — correlate each frame against a fixed template. There is no
  template; Saturn's size, phase and roll all change.
- **Integrate, then high-pass.** Integrate the pairwise residuals to get a
  cumulative error estimate, then subtract a temporally smoothed version of it.
  The fast component (jitter) is corrected; the slow component (drift) is left
  with SPICE, which is the absolute reference we trust.

**Taking the third.** It cannot drift by construction — the low-frequency part
is removed rather than accumulated — and it is exactly what Q1 and Q2 asked for
("very smooth"; "smoothed from the start"). The smoothing window is a config
dial.


## 2. What is correlated

Not whole frames. **A patch centred on Saturn's predicted position in each
frame**, which is the change that makes the measurement well-conditioned:

- Saturn is at the patch centre in both frames *by construction*, so the
  expected residual is ~0 and the search window can be small. That structurally
  excludes the 224 px spurious answers of brief §8.3.
- The frame boundary — the measured dominant trap (brief §8.1) — usually falls
  outside the patch entirely.
- Patch size scales with Saturn's predicted size, so the correlator sees the
  planet rather than mostly sky.

Preprocessing, each step for a reason established by measurement or by the
artifact catalogue:

1. **De-rotate** each patch by its own `rotation_deg`, so both are in the
   stabilised orientation and the up-to-15° roll step between adjacent frames
   cannot decorrelate the rings. The angle is known; there is no reason to make
   the correlator discover it.
2. **Mask what is not scene**: GEOMA's exact-zero padding, pixels below
   `NORMALIZE_PEDESTAL_FLOOR_DN` (the `KI-25`/`KI-29` missing-data regions), and
   the read-out-editing flanks, which are known exactly from `EDIT_MODE_ID`
   (`1:2` keeps columns 263–732, `3:5` keeps 216–780). Masked pixels are set to
   the patch median so they contribute nothing to the correlation.
3. **Normalise locally** — subtract the median, divide by the robust scale — so
   the result does not depend on the brightness map. This is what makes turn 16
   and future item 5 unable to invalidate this turn.
4. **Hann window.** Measured to be the fix for the zero-shift lock (brief §8.1);
   cropping is not.

Then phase-correlate, take the peak inside a bounded search radius, and refine
to sub-pixel with a parabolic fit on the three points about the peak.


## 3. When it refuses

The brief's §5 list, plus one that came out of the measurements — the peak
strength is *not* a usable confidence (a zero-lock scored 3.88 while missing
137 px of real motion, brief §8.3). So:

- **Bidirectional consistency.** Correlate A→B and B→A; a real shift is
  antisymmetric. Disagreement beyond a couple of pixels means the peak is not a
  shift. This replaces peak-to-next-peak as the confidence measure.
- **Bounded residual.** Where SPICE is trusted the prior is good to ~11 px
  frame-to-frame; a demanded correction beyond `REGISTER_MAX_RESIDUAL_PX` is a
  detector failure, not a discovery.
- **Not comparable**: camera change, or a time gap over
  `REGISTER_MAX_GAP_MINUTES` (the cadence has a p90 of 39 min and a maximum of
  4,277 min — `KI-15`).
- **No prior to correct**: `centering` is not `'saturn'`. Handled separately in
  §5.
- **Nothing to correlate**: predicted Saturn below a few tens of pixels, or the
  patch almost entirely masked.

Refusing means the frame keeps its SPICE prediction unmodified — today's
behaviour — so a refusal can never make a frame worse than it is now. Every
refusal reason is stored.


## 4. Where it lives

New stage `register`, `depends_on = ("ingest", "qc", "spice", "saturn_centered_scaled")`,
writing one row per `is_used` frame:

```
register(product_id PK, drow REAL, dcol REAL,        -- the applied correction
         raw_drow REAL, raw_dcol REAL,               -- before smoothing
         peak REAL, consistency_px REAL, gap_minutes REAL,
         status TEXT)                                -- applied | refused:<reason>
```

Storing the pre-smoothing measurement alongside the applied correction means the
smoothing window can be retuned without re-measuring, and "why was this frame
not corrected?" is a query.

**`saturn_centered_scaled` consumes it.** That inverts the current dependency —
registration needs `zoom` and `rotation_deg` from the schedule, and the schedule
needs the correction. Resolved by splitting: registration reads the schedule's
*geometry* columns, and the centre point is recomputed. Simplest correct form:
`register` depends on `saturn_centered_scaled`, and `saturn_centered_scaled`
gains a second pass that applies the correction to `center_row`/`center_col`.
Given the stage is seconds to run, a second pass is cheaper than restructuring.

The export needs **no change** — it reads `center_row`/`center_col`, the same
property that let turn 14 add a centring mode without touching it.


## 5. The degraded-pointing window (Q7)

The user asked to try. It is the harder half and it is scoped so that failing is
acceptable and visible.

Inside a degraded window there is no usable prior — that is why `centering` is
`'source'` there. But the window is a *contiguous block* bounded on both sides by
frames where SPICE is trusted. So: chain the pairwise residuals **within the
block only**, and anchor the chain at both ends to the trusted frames either
side. Drift is bounded by construction because the block is short (521 frames
total across the windows, in a few runs) and both endpoints are pinned.

Search must be wide there — the user is right — because the starting point is
the frame centre rather than a prediction. Wide search is also how the correlator
produces its worst answers, so within the window the bidirectional-consistency
gate is the only thing standing between us and nonsense, and the result gets
looked at before it is kept.

**If it does not work, it is reported and the window keeps today's behaviour.**
`KI-7` stays open in that case.


## 6. Config

```python
REGISTER_PATCH_SCALE          # patch size as a multiple of predicted ring diameter
REGISTER_MAX_SEARCH_PX        # bounded search radius, trusted-prior frames
REGISTER_WIDE_SEARCH_PX       # degraded-window frames
REGISTER_MAX_RESIDUAL_PX      # beyond this, refuse
REGISTER_MAX_CONSISTENCY_PX   # bidirectional disagreement tolerance
REGISTER_MAX_GAP_MINUTES      # beyond this, frames are not comparable
REGISTER_SMOOTH_FRAMES        # temporal high-pass window
```

Values chosen from measurement where one exists, and recorded in the comment
next to each, per the convention turn 13 set for `NORMALIZE_PEDESTAL_FLOOR_DN`.


## 7. Verification

The standing lesson applies: `KI-10` and `KI-22` both shipped because stored
values were verified and rendered pixels were not.

**Unit** (`tests/test_register.py`), synthetic frames:

- a known shift is recovered to sub-pixel accuracy;
- a frame pair with **no** shift returns ~0 rather than locking onto an edge;
- a stationary high-contrast border does not capture the answer — the §8.1
  regression, built as a test so it cannot come back;
- bidirectional consistency rejects a fabricated asymmetric "peak";
- a masked missing-data band does not move the answer;
- refusal paths return the SPICE prediction unchanged.

**Against the archive**, before rendering:

- the residual against SPICE, measured as in brief §8.3, must come down from its
  median of 41 px;
- the census of applied vs refused, by reason;
- **no frame displaced by more than `REGISTER_MAX_RESIDUAL_PX`** — the brief's
  "no frame moves further from Saturn than it is today".

**Rendered**, which is the claim:

- re-measure the frame-to-frame centroid step per regime exactly as §1 of the
  brief did, and report before/after. The approach segment's p90 of 68 px on a
  205 px Saturn is the number that has to move.


## 8. Documentation

- `SPEC.md`: new stage; the two aesthetic rules Q1/Q2 supersede — *"a little
  residual motion reads as real footage"* and *"hard lock before smoothing"* —
  amended rather than quietly contradicted, per the user's instruction.
- `KNOWN_ISSUES.md`: `KI-5` gains what registration removed and what it did not;
  `KI-6` is noted as no longer blocking item 4 (the CoG half is dropped, Q3);
  `KI-7` closed or not depending on §5; `KI-18`'s correlator warning corrected
  against the measurement in brief §8.1.
