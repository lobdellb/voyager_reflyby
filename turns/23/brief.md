# Turn 23 — rotation carry-forward during untrusted pointing

*Written by Claude from the user's instructions of 2026-09-12, given
conversationally and retroactively, after the work was already built,
measured, and reviewed — recorded here per the project's turn discipline
rather than left as an undocumented session edit. There is no `plan.md`: by
the time this brief was written the whole arc (design, build, measure,
decide) had already happened in conversation, so the plan and the record are
the same document.*

Surfaced while investigating turn 22's Q6 (the orientation hazard flagged in
`turns/22/brief.md`): the user provided a hand-checked list of specific frame
ranges from the turn-21 delivered render (`export_saturn_stabilized_
20260912_155048`) showing wrong or wobbling tilt, and asked what was causing
it and whether it was worth fixing.


## 1. What was wrong, and why it wasn't new

`scale_schedule.rotation_for` returns exactly `0.0` whenever `centering !=
"saturn"` — a `KI-16` pixel-contradicted frame, or a `KI-7` degraded-pointing
window — on the reasoning (turn 7) that a record too untrusted to centre on is
too untrusted to rotate by. Sound reasoning, undesirable visible result: a
snap from the held target angle down to 0° and back on every such frame.

This was never an unknown defect. Turn 7's own commit message, at the time it
shipped, said: *"I don't like the 0 angle tilt, we need to fix that."* It was
never formalized as an issue or revisited until the user's frame list in turn
22 gave something concrete to check against. Checked directly (`saturn_
centered_scaled`) before touching anything: every one of the user's flagged
frames had `rotation_deg` exactly `0.0` and `centering` either `'contradicted'`
or `'source'`, confirming the mechanism precisely.

The user separately recalled trying a "carry forward" fix for this before,
without being sure — history search found no such implementation anywhere in
this codebase's history; only the original "zero" behavior, disliked at the
time. Likely a different attempt (or a different problem) being misremembered,
not a repeat.


## 2. The fix

`config.SCALE_ROTATION_CARRY_FORWARD` (on by default): `SaturnCenteredScaled
Stage` now carries the last trusted rotation forward across untrusted rows
instead of resetting it — the same "don't reset what was already trusted"
pattern `register` already uses for `unmatched` frames. `rotation_for` itself
is untouched (still pure, still tested at exactly `0.0`); the override lives
in the stage's own sequential loop, computed over *every* `is_used` image in
true time order across both cameras (Saturn's true tilt doesn't depend on
which camera observed it), and seeded from the database on a resumed run
rather than starting blind. Position/centring logic is completely unaffected
— only the tilt changes. 4 new tests (`tests/test_saturn_centered_scaled_
stage.py`), full suite green (377/377).

Cheap to build and to run: unlike every other experiment this session,
rotation is applied only at export time and `register` never reads it, so
this needed no `register` rebuild — the `saturn_centered_scaled` recompute
took 5 seconds.


## 3. What was measured, and the decision

A full comparison render (`export_saturn_stabilized_20260912_203147_
rotation_carry_forward`) against the four ranges the user flagged:

| range | before | after |
|---|---|---|
| 01819–25 | tilted to the right (`contradicted`) | **fixed** |
| 02406–17 | tilted to the right (`contradicted`) | **fixed** |
| 02566–72 | tilted to the right (`contradicted`) | **fixed** |
| 04162–4252 (3-day degraded window) | tilted, wobbling | roughly right level, **still wobbles** |

User's verdict: first three ranges "just fine, no other remediation needed."
Adopted (`SCALE_ROTATION_CARRY_FORWARD = True`), main DB promoted from the
already-computed comparison DB rather than recomputed a second time.

**The residual wobble was investigated, not left unexplained** — full
writeup in `KI-36`. Short version: two things are wrong in that window, not
one. Position is confirmed badly wrong directly (`register` applies 300–430
canvas px corrections at 0.97–0.99 agreement there — real content really is
moving that much, uncorrected by "source" placement). Rotation is also wrong,
not just noisy: the raw predicted twist sits ~9° off from the trusted values
at the window's edges — a smoothly-tracked but *wrong* record, not a
degraded-but-right one. A single frozen value can hold the right ballpark but
can't track whatever the real tilt is doing frame to frame, because nothing
measures it directly.

**Decision: don't build a dedicated fix.** The residual affects ~90 of 9,258
frames (~1%, ~3 seconds). The natural fix exists as a likely near-free
byproduct of turn 22's limb-fit work (a full ellipse fit recovers orientation
alongside center, and `register`'s high agreement in this exact window is a
good sign the image content itself is fine, not a noise problem) — so this
is parked on that turn's outcome rather than built standalone. If turn 22's
center-only fit works well, extending it to report orientation and applying
it here is the next move; if not, this stays as `KI-36` describes it.


## 4. Not in scope

- Fixing the degraded-window residual — explicitly parked on turn 22 (§3
  above, `KI-36`).
- Anything about position in this window — `register` is already correcting
  it (confirmed, not assumed); this turn touched rotation only.
