# Turn 30 — ranking and attributing registration jumps for hand review

*Written by Claude from the user's instructions of 2026-10-18/19, given
conversationally. §1 restates the ask. §2 grounds it against the current
`register` table. §3 is the proposed scope. §4 is explicitly out of scope.
§5 is open questions.* **Revised twice** on 2026-10-19: once to drop the
notebook in favor of persisted metrics + bucketed renders, and again to
switch from five fixed-px-threshold buckets and side-by-side panels to
**three percentile buckets** and a **red/green overlay** composite — plus
two points still genuinely open (§5).

## 1. Direction, from conversation

`KI-32` (large, ungated frame-to-frame shifts near closest approach — 2.8%
of chained frames land >200px apart) is not going to be closed by further
`register.py` robustness work. [[registration-robustness-decision]] in
memory records that decision pending; this turn settles it in favor of the
other branch: **a hand-correction tool**, where the user looks at the
frames where the film visibly jumps and drags the next frame into visual
alignment, rather than trusting the correlator to get it right everywhere
on its own.

That tool needs a short list to work from. This turn is the funnel in front
of it:

1. Compute a **per-frame jump metric** — reusing turn 20's technique (§2) —
   and **persist the metric itself** (not a precomputed rank — see Q2 in
   `turns/30` history, now resolved) attached to the frame data.
2. Render, for a sample drawn from that ranking, a **red/green overlay**:
   the prior frame in the red channel, the current (jump) frame in the
   green channel, summed into one RGB image — so a well-aligned region
   reads as yellow and a misaligned one shows red/green separation at a
   glance, no side-by-side comparison needed.
3. Sort those renders into **three directories by percentile**, not by a
   fixed pixel threshold: **worst 10%**, **10th–20th percentile**, and
   **best 50%** — explicitly so the middle 20–50% band is *not* rendered.
   The stated purpose is a **sorting sanity check**: confirm the worst
   decile actually looks like real jumps and the best half actually looks
   stable, which a fixed px cutoff can't confirm on its own (it could be
   consistently wrong at every threshold).

No manual-alignment interaction yet — that's still a later turn, once
there's a reviewed, trusted ranking to build it against.

## 2. What turn 20 designed, and today's numbers

Turn 20 (`turns/20/brief.md` §3–§4.1) derived a ranking statistic from
`register`'s own drag step rather than inventing one: `e(t)`, the rendered
distance between the canvas centre and the CoG drag target, follows a known
decay recurrence —

```
e(t) = (1 - alpha) * ( e(t-1) - shift(t) - Δtarget(t) )
```

— so **the rise in `e`** (`delta_e`), not `|shift|` alone, is what predicts
a visible on-screen lurch: a shift that closes the gap to the anchor is
invisible even if large, and a shift that opens it is a jump even if small.
Turn 20 also found the rise splits into two separable causes — the
correlator (`shift`) and the anchor itself jumping (`Δtarget`, CoG moved,
correlator innocent) — worth carrying as a label on the metric, not a gate.

It was never built (`turns/21/brief.md` confirms turn 21 went straight to
the offset clamp instead, `KI-35`), and every number in `turns/20` predates
that clamp, so it needs re-measuring rather than resurrecting as-is.

**Re-measured against the live `register` table** (8,795 chained/unmatched
frames, post-`KI-35`), the percentiles this turn's buckets actually cut at
today:

| percentile of `delta_e` | value | matches |
|---|---|---|
| 50th (median) | **−0.17px** | most frames: the drag closes the gap slightly, not opens it |
| 80th | **25.3px** | boundary of the un-rendered middle band |
| 90th | **44.6px** | **worst-10% cutoff** — 879 frames |

So: **worst 10%** = 879 frames above Δe ≈ 44.6px, **10th–20th** = 879 frames
between Δe ≈ 25.3px and 44.6px, **best 50%** = 4,397 frames below the
median (≈0px or negative — the anchor and the chain already agreeing). The
median landing almost exactly at zero is itself informative: for half the
film the drag is already doing nothing because there's nothing to correct,
which is exactly the "best 50%" control sample's point.

## 3. Proposed scope for this turn

**1. A jump metric, persisted.** For every chained/unmatched frame in
`register`:

- `e` — distance from the frame's final canvas position (`canvas_drow`,
  `canvas_dcol`) to its CoG drag target, the same quantity `register.py`
  already computes internally for the drag;
- `delta_e` — `e(t) - e(t-1)` within the same chain — the ranking
  statistic;
- `attribution` — `correlator` / `anchor` / `both` / `n/a`, turn 20 §4.1's
  decomposition of `delta_e` into the `shift` and `Δtarget` terms (`n/a`
  for `unmatched`/`seeded`).

No `rank` column — per your answer, rank is derived on demand (`ORDER BY
delta_e`) whenever the buckets are built, not stored. No image loads needed
for any of this — it's pure arithmetic over `register`,
`saturn_centered_scaled`, and `image_cog`, all already in the DB.

Lives in a new table (`register_jump`, keyed by `product_id`), not new
columns on `register` itself — adding columns to `register` would mean
dropping and rebuilding that table under this repo's no-migrations rule,
which re-runs every image correlation, not just this cheap derived math.
Built by its own lightweight stage, `depends_on = ("register",)`.

**2. A percentile-bucketed overlay render.** Rank all frames by `delta_e`
(descending), split at the 90th/80th/50th percentiles into the three bands
in §1, and for every frame in the worst-10%, 10th–20th-percentile, and
best-50% bands:

- render the **prior frame and the current (jump) frame as they'd actually
  appear in the exported film** — through `export`'s own placement
  (corrected centre, zoom, rotation), the same canvas both frames would
  occupy;
- put the prior frame's rendered intensity in the **red** channel and the
  current frame's in the **green** channel, blue left at zero, so the two
  frames are summed into one composite rather than shown side by side —
  aligned content reads yellow, misaligned content separates into red/green
  fringes;
- caption it with `product_id`, frame number, `delta_e`, `attribution`,
  `shift` magnitude, and `agreement`;
- write it into `output/register_jump_triage/{worst_10pct,
  next_10pct, best_50pct}/{product_id}.png`, plus an `index.csv` (same
  shape as `bad-image-triage`'s) listing every rendered frame's metrics —
  modeled directly on that existing tool's shape (candidate set → rendered
  sheets per class → index.csv).

## 4. Explicitly out of scope

- **The manual-alignment interaction itself** — dragging a frame to a new
  position and having that stick. That's a later turn, once this turn's
  browsing has confirmed the metric sorts correctly.
- **Any verdict/label file.** The correction tool (later) is what will
  produce a verdict worth recording — writing a label schema now, before
  that tool exists, risks guessing its shape wrong.
- **Any change to `register.py`'s own behavior** — no new clamp, no change
  to what `export` renders today. This turn only reads the existing table
  and adds a place to store numbers derived from it, plus a batch render.

## 5. Open questions — two still genuinely open

| | question |
|---|---|
| **Q1 (resolved)** | No cutoff on the stored metric — compute and store `e`/`delta_e`/`attribution` for every chained/unmatched frame, full population. The percentile bands are only applied at render time, not baked into storage. |
| **Q2 (resolved)** | Store the metric values, not a rank. |
| **Q3 (resolved)** | No notebook. The three directories of red/green overlay PNGs plus `index.csv` are the entire deliverable. |
| **Q4 (resolved)** | Just the pair — prior + current only, no extra neighboring-frame context in v1. |

`plan.md` follows.
