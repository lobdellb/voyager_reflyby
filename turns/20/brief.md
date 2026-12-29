# Turn 20 — tools for looking at registration failures

*Written by Claude from the user's instructions of 2026-08-30. The three items in
§1 are the user's. Everything measured in §3–§5 is mine. §7 is the list of
questions; none of them block, but two change what gets built.*

Turn 19 removed registration's defences (`KI-32`) and the film improved
substantially — the median and p90 of Saturn's frame-to-frame movement fell in
every segment. What it left behind is a tail: **256 steps over 200 canvas px**,
concentrated near closest approach, applied with nothing to gate them, and no way
to look at one. This turn builds no pipeline change at all. It builds the
instruments for deciding what the next pipeline change should be.


## 1. What I want to be different

1. **A frame inspector.** A notebook showing three consecutive frames, centred on
   a frame selected by product id, by output sequence number, or by stepping
   forward and back. Each frame carries a vector showing how far its underlying
   image was translated. Below the three, the correlation image of each against
   its predecessor. Plus whatever metrics are useful.
2. **Better anchors than the brightness centre of gravity.** Brainstorm
   estimators that sit close to, and move with, Saturn's true centre. Gradual
   drift from the sun/spacecraft geometry is acceptable and does not need
   correcting.
3. **A decay-pattern detector.** Theory: a bad correlation is visible as an
   exponential decay in the rendered distance between Saturn and the brightness
   centre of gravity. A notebook that finds these and shows the few frames either
   side, with product id and output sequence number.

Item 2's deliverable is `turns/20/anchor_options.md`, written alongside this
brief. Items 1 and 3 are notebooks and are what `plan.md` builds.


## 2. Why this is a turn about tools

The thing that has repeatedly cost this project time is a plausible number that
was never checked against a case with a known answer — `KI-26`'s band detector,
`KI-30`'s half-scale scorer, `KI-31`'s negated agreement. Each was validated
where it agreed with expectation. The common missing piece was the ability to
put one failing case on screen next to the number that described it.

`KI-32` is the current instance. It says plainly that "nothing distinguishes the
two cases at present" — a spurious match from a real slew — and that the
materials to investigate are stored per frame. They are; nothing reads them.


## 3. The decay theory is correct, and it is exact

Item 3 is right, and it is better than a heuristic: the decay is a closed-form
consequence of how the stage works, so the detector can be derived rather than
tuned.

Write `e(t)` for the rendered distance between the brightness centre of gravity
and the point the canvas is centred on — the residual the drag is trying to
close, in canvas px. The stage computes

```
offset(t) = (1-a) * (offset(t-1) - shift(t)) + a * target(t)
```

so, subtracting `target(t)` from both sides,

```
e(t) = (1-a) * ( e(t-1) - shift(t) - [target(t) - target(t-1)] )
```

with `a = drag_alpha(1.0 s, 30 fps) = 0.02284`, i.e. **a decay of 0.977 per
frame, half-life 30 frames**. A measured shift enters `e` directly and then decays
geometrically. That is exactly the described pattern.

Measured over the 9,168 rows now in `register`:

| | |
|---|---|
| predicted per-frame decay | 0.977 |
| **measured** `e[i+1]/e[i]` after a jump | **0.98** |
| predicted `e[i+30]/e[i]` if nothing else arrived | 0.50 |
| measured | 0.64 (new shifts keep arriving) |
| `e` on quiet frames (`shift` < 50 px) | median 54 px |
| frames with `e` > 300 canvas px | **723 (7.9%)** |

So the signature is real and the detector is a derivation, not a fit.


## 4. What the decay adds, and what it does not

This section decides what notebook 2 keys on, so it is worth being slow.

**What it does not add is *finding* large steps.** `shift_drow` / `shift_dcol`
are stored per frame. "Where did the correlator apply a big jump?" is already a
one-line query, and the decay tells us nothing we could not sort a column for.

**What it does add is consequence.** A large shift is not automatically a
problem. If Saturn genuinely moved 300 px between two frames — the platform
slewed, and near closest approach it slewed a lot — then a 300 px shift is the
correct answer and the film is *better* for it. What distinguishes a good large
shift from a bad one is what it did to the picture: did it put Saturn nearer the
middle of the canvas, or further away?

`e` is exactly that quantity. It is the rendered distance between the anchor and
the point the canvas is centred on — how far off-centre Saturn ends up. So:

- a shift that **decreases** `e` moved Saturn toward the centre. The correlator
  and the anchor disagreed and the correlator won;
- a shift that **increases** `e` pushed Saturn off-centre, and the drag then
  spends ~100 frames (3.3 s of video) dragging it back. That slow crawl back is
  the exponential decay you predicted, and on screen it is a lurch followed by a
  slide.

**So the ranking statistic is the rise in `e`, not `|shift|`.** That is the whole
of what the decay buys, and it is the thing `KI-32` says is missing.

### 4.1 But the naive version of that detector is wrong, and here is the fix

I built the ranking, measured it, and it does not do what §4 above claims.
Recall the recurrence from §3:

```
e(t) = (1-a) * ( e(t-1) - shift(t) - Δtarget(t) )
```

**There are two terms that can push `e` up, not one.** `shift` is the
correlator. `Δtarget` is the *anchor moving* — the centre of gravity jumping
somewhere else between two frames, with the correlator entirely innocent.
Ranking on the rise in `e` finds both, and cannot tell them apart.

Measured on the 155 frames where `e` rises by more than 150 canvas px:

| | |
|---|---|
| where `\|shift\|` > 150 px — **the correlator did it** | 55 (35%) |
| where `\|shift\|` < 50 px — **the anchor jumped, not the correlator** | 53 (34%) |
| median `\|shift\|` at these events | 91.7 px |
| median anchor movement at these events | **298.6 px** |

At every threshold from 100 to 500 px, only ~40% of events are attributable to a
large shift. **A third of what the naive detector flags is the anchor moving**,
which is a real defect worth seeing but is a completely different defect, wanting
a completely different fix.

The fix is free, because both terms are stored: **attribute each event**. The
recurrence is exact and its two contributions are separable per frame, so the
notebook labels every event `correlator` / `anchor` / `both` rather than merely
ranking it. That is a strictly better instrument than the one item 3 asked for,
and it falls out of taking the decay seriously as an equation rather than as a
pattern to match.


## 5. The anchor: accurate but jittery, which is why the drag works

**I had this wrong in the first draft of this brief and you were right to push
back.** The correction matters because it changes what item 2 should optimise.

I wrote that the anchor is "four times noisier than the error it corrects". The
number was right and the conclusion drawn from it was not, because I reported the
anchor's *noise* without reporting its *accuracy*, which made it read as an
indictment of the centre of gravity. Your objection — the film is far more stable
anchored on the centre of gravity than on SPICE — is correct, and it is
measurable.

Using the chain's own position as the reference (it is content-tracked, so it is
the best available estimate of where Saturn actually is), over all 9,168 frames,
in canvas px:

| | distance from the chain's position | frame-to-frame movement of that distance |
|---|---|---|
| **centre of gravity** | **58.6** (p90 246) | **40.0** (p90 131) |
| **SPICE prediction** | 142.5 (p90 309) | 13.2 (p90 68) |

Both of my claims and both of yours are in that table, and they do not conflict:

- **The centre of gravity is 2.4× closer to the truth.** That is why the film is
  far more stable anchored on it, exactly as you say. SPICE carries a large,
  slowly-varying error (`KI-5`: 38 px median, per-month bias swinging −8 to
  +35 px) and dragging toward it would drag toward that error.
- **The centre of gravity is 3× jumpier frame to frame.** 40 canvas px against
  SPICE's 13.2, and against the 12.8 canvas px of jitter the chain removes.

This is an ordinary bias/variance split. SPICE is **smooth but wrong**; the
centre of gravity is **right but jumpy**. And the reason the current design works
is that **the drag is a low-pass filter**: at `a = 0.023` the anchor's
frame-to-frame noise is multiplied by 0.023 and disappears (~1 px median), while
its low-frequency accuracy is exactly what survives. The design is already
extracting the good half of the centre of gravity and discarding the bad half.

**Which sharpens item 2 considerably.** The question is not "what is a more
accurate anchor" — the centre of gravity is already the accurate one. It is:

> the drag half-life is set by how *noisy* the anchor is, not by how *accurate*
> it is. Drift control is currently slow because it has to be. A quieter anchor
> of the same accuracy buys a shorter half-life and therefore tighter drift
> control, for free.

That reframes `anchor_options.md`: the prize is variance reduction on an
estimator we already trust, and the cheapest option there — a 15-frame rolling
median, which cuts the noise from 44 to 4.3 px while moving the anchor 40 px —
goes from a curiosity to the leading candidate. It is doing by hand what the drag
is doing by accident, but without paying 30 frames of lag for it.

**One thing that is *not* the cause of the noise.** The obvious suspect — 84% of
consecutive pairs change filter, so a passband-dependent centroid would alternate
— is not supported: filter-*unchanged* pairs move the target a median 62 px
against 42 px for changed ones, which is the wrong way round.

For item 3's interpretation the consequence is §4.1's: a flagged frame is one
where the correlator and the anchor disagree, either can be at fault, and the
notebook must attribute rather than merely flag.


## 6. What I propose to build

Two notebooks, `inv notebook-register` and `inv notebook-register-decay`, plus
shared helpers in `notebook_helpers.py`. No stage changes, no schema changes, no
re-render. Details in `plan.md`; the decisions I have made and would like checked
are §7.

The one piece of real machinery is a **re-measurement path**: given a pair, recompute
the correlation surface and *all* candidate peaks with their agreement scores, not
just the winner. `register` stores which candidate won; it does not store what it
beat. Seeing the shortlist is the difference between "the correlator was wrong"
and "the correlator picked wrong from a shortlist that contained the right
answer", and those want different fixes. Cost is ~0.3 s per pair at zoom <= 1 and
~1.3 s above it, which is fine interactively and impossible over the archive.


## 7. Questions — all answered 2026-08-30

| | question | **answer** |
|---|---|---|
| **Q1** | Which image should the three panels show — the **rendered canvas** (what the eye sees, via `export.place_on_canvas`), or the **working patch** (what the correlator actually sees: output scale, dropout-masked, apodised)? | **Both, toggled**, defaulting to the rendered canvas |
| **Q2** | "How much we translated the underlying image" is ambiguous between `shift_*` (the step against the previous frame) and `canvas_d*` (the accumulated offset relative to SPICE). | **Draw both**, in different colours, from the canvas centre — plus a third for the drag target, since the angle between it and the shift is the whole story on a suspect frame |
| **Q3** | Sequence numbers exist only relative to a rendered run, and there are eight in `output/`. | **The latest render**, resolved at notebook load from the newest `output/export_*/frames.csv`, selectable from a dropdown |
| **Q4** | Rank by the increase in `e`, or by fitting an exponential to a window of `e`? | **Rank by the increase in `e`**, *attributed* per §4.1, and draw the predicted 0.977 envelope rather than fitting it. Fitting a decay whose rate we know exactly would measure `a` back out of our own arithmetic |
| **Q5** | Should either notebook write anything back? | **Yes — write a JSON decisions file.** Scope in §7.1 |

### 7.1 The decisions file (Q5)

`data/inputs/registration_labels.json`, hand-written through the notebooks and
read by nothing this turn — like `image_quality_labels.json` before `qc` consumed
it, it becomes an input to a later change rather than a live control.

`KI-17` is the standing lesson about what such a file must carry: a bare list of
ids records a verdict with no reason and no alternative to one blunt action, and
that cost this project an unaudited exclusion list for several turns. So each
entry gets a **product id**, a **verdict**, a **free-text note**, and the
**measured evidence at the time of labelling** (`shift`, `agreement`,
`candidate_rank`, `e` before/after, the §4.1 attribution) — so a verdict can be
re-examined when the thing that produced it changes.

Verdicts are the distinctions §4.1 makes, because those are what we can actually
tell apart:

| verdict | meaning |
|---|---|
| `bad_correlation` | the shift is wrong; the correlator matched something that is not Saturn |
| `real_motion` | the shift is large and correct; the platform genuinely slewed |
| `bad_anchor` | the shift is fine; the centre of gravity jumped |
| `unclear` | looked at, could not tell — recorded so it is not looked at twice |

Absence means **nobody has looked**, never "it is fine" — the `KI-21` rule, and
the only rule that stays safe as the file grows. Both notebooks write to the same
file, since a frame reached from either one deserves the same verdict.


## 8. Not in scope

- Any change to `register`, the drag, or the anchor. Item 2 produces a written
  comparison of options; **choosing one and building it is a later turn**, and it
  should be chosen with these notebooks in front of it.
- `KI-32` itself. This turn builds what is needed to close it and deliberately
  does not close it.
- Re-rendering the film.
