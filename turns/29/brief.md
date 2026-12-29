# Turn 29 — validating the translation detector on synthetic ground truth

*Written by Claude from the user's instructions of 2026-09-22/23, given
conversationally as the user was going to bed ("I'm going to let you try
what you like"). No further back-and-forth is possible before building, so
every judgment call below is stated explicitly and made rather than left
open — reversible on review.*

## 1. What this is

The first real test of the "something clever" direction from this session's
strategic discussion: register's whitened phase-correlation machinery, not
against two real frames, but against **two synthetic renders of the same
known configuration, one deliberately mistranslated** — a controlled,
perfect-ground-truth stand-in for "SPICE's prediction vs. the true pointing"
before ever touching a real image's noise.

**For every one of turn 27's 5,184 parameter configurations:**
1. Render the **predicted** image at that configuration exactly as before
   (the "SPICE says Saturn is here" image).
2. Draw a **random pixel translation** `(dr, dc)`, "significant" relative to
   the frame (§2), and render a second, **true** image — the identical
   configuration, with the canvas re-centered by that translation (the
   "where Saturn actually is" image — exactly the same "predicted vs. true
   center" mechanism already established for pointing offset in turns 25-27,
   just now the *unknown* to be recovered instead of a swept parameter).
3. Run the detector on `(predicted, true)` — it does not see `(dr, dc)` —
   and get back its own estimate `(dr_hat, dc_hat)`.
4. Score the recovery: `(dr_hat - dr, dc_hat - dc)`.

The point is not whether this reproduces the real problem exactly (it
doesn't — no image noise, no reseau marks, no dropout bands, all the mess
real Voyager frames carry) — it's whether the *matching machinery itself*
correctly recovers a *known* translation across the *whole diversity* of
geometric configurations already characterized (heavy truncation, near
edge-on rings, tiny/huge Saturn), before spending any effort on real-image
mess. Directly answers the user's own stated worry from the prior turn
("I'm a little concerned the other parameters might be a little wrong") —
by testing translation recovery *across* that whole parameter range, not at
one fixed reference configuration.

## 2. Decisions made, not asked (§0's constraint — no one to ask)

- **Detector = `register.select_shift`, called directly, no `anchor`.**
  `register.py` already exists, is tested, and is exactly "search globally,
  let agreement choose" — the thing to validate, not reinvent. `anchor`
  (the CoG-proximity prior) is deliberately omitted: it would bias the
  search toward small offsets, which is exactly wrong for honestly testing
  recovery of large ones. `measure_chain_step`'s source-cropping/zoom
  machinery is bypassed — both rendered images are already fixed-size
  canvas arrays, not a raw source frame needing extraction, so
  `prepare_working` is called on each directly, with an all-valid mask
  (nothing in a synthetic render is GEOMA-padded or missing).
- **Translation range: uniform, independent per axis, ±200px** (`pane_px`
  640 — about 31% of the frame per axis, "significant" without guaranteeing
  every case pushes Saturn fully off-canvas). One config constant, easy to
  widen later. A fixed random seed, so a re-run reproduces the same numbers.
- **The translation is injected on top of each configuration's own existing
  pointing-offset parameter**, not replacing it — some already-truncated
  configurations will end up with little or nothing visible in the *true*
  image after the added shift. That's a real, informative outcome (does the
  detector correctly report failure there, not a wrong confident answer?),
  not a case to filter out.
- **Sign convention gets settled by test, not derivation.** Turns 25-27
  already leaned on "canvas re-centering" for pointing offset without
  needing to hand-verify the sign each time; this turn is the first time
  the *recovered* value has to match a *known* injected value exactly, so a
  dedicated round-trip test (render two configurations differing only by a
  known `(dr, dc)`, confirm the detector recovers exactly that, with the
  right sign) is written and passed before the full run — the same
  discipline turns 25-27 used for every piece of new geometry.
- **Output, all 5,184, not a curated subset** — matching this session's own
  established precedent (turn 22: "every image that would have appeared,"
  not a guessed-at sample). One annotated PNG per configuration (predicted
  | true, both panes captioned with the true/detected/error numbers), plus
  one CSV row per configuration carrying every one of the 7 original
  parameters alongside the injected translation, the detected translation,
  the error, and `register`'s own `agreement`/`ok`/`reason`/`rank` — so a
  later pass can slice by any combination of parameters, exactly the "figure
  out in what cases it's messing up" the user asked for.
- **A short text summary, not a full stratified breakdown.** Aggregate
  recovery statistics (count ok, error percentiles) belong in a summary;
  slicing by which of the 7 parameters predicts failure is exactly the
  investigative work the CSV exists for, not something to pre-decide and
  bake into a fixed report.

## 3. Not in scope

- Any image realism/noise/domain-randomization — explicitly a later
  question, and only relevant once a CNN is actually on the table (this
  session's own conclusion two turns ago: realism matters for training
  data, not for matching real pixels directly).
- The `anchor` prior, or any other refinement to `register.select_shift`
  itself — this turn tests what already exists, unmodified.
- Testing against any real Voyager frame — synthetic-vs-synthetic only,
  by design (§1).
- Rotation/scale recovery — translation only, per the user's explicit
  scoping ("detects a random translation").
