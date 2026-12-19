# How pinning works, and why the film still jumps

Written by Claude on 2026-12-18 to explain the jumps Bryce logged in
`turns/49/render_observations.csv` (the 12-17 render). The numbers in it come from
the solve that render used (`orb_solve`, last run 2026-11-24). It describes; it
changes nothing.

**The short version.** Each photo's position comes from one big fit that tries to
satisfy two things at once: the computer's photo-to-photo measurements (*links*)
and your hand placements (*pins*). A pin is close to absolute. When pins in two
places disagree with the links between them, the fit does not spread the
difference out as a slow drift. It puts all of it at one or two places, throws
out the links there, and the film jumps there. The review checks pins and photos
one at a time, never the boundary between two photos, so these places do not
show up.

---

## 1. Two numberings, and the unit

| | counts | what one number is | used by |
|---|---|---|---|
| **render frame** | 0–2493 | one frame of `video.mp4`; a colour frame combines 2–4 photos | your observations, `frames.csv` |
| **tool #** | 0–8773 | one photo (one filter) | the pinning tool, `orb_solve` |

So render frame 889 is the orange photo tool #4057 plus the violet photo tool
#4056, and the next render frame, 890, is built on tool #4060. Every tool #
below has a `#`.

Distances are in **film px**: pixels of the 1000-px render frame. The solve works
on a 2000-px canvas, so 1 film px = 2 of its px.

## 2. What sets a photo's place in the film

| part | decided by |
|---|---|
| zoom | the scale schedule (`saturn_centered_scaled`) |
| rotation | the schedule, corrected by `rotation_fix` |
| **position** | **the solve (`orb_solve`): links + pins** |

The jumps in this note are position. Pins and links only ever move a photo
sideways or up and down.

```mermaid
flowchart LR
    F[orb_features<br/>keypoints per photo] --> M[orb_matches<br/>pairs up to 16 apart]
    M --> R[rotation_fix]
    R --> L[orb_links<br/>one shift per pair]
    L --> S[orb_solve<br/>positions + review]
    P[(your pins<br/>register_override)] --> S
    S --> T[pinning tool<br/>walks the review list]
    T -->|save| P
    S --> E[export-colour<br/>the render]
```

## 3. Links: what the computer measures

Each photo is matched against the photos 1, 2, 3, 5 and 8 after it. A **link**
says "photo B sits this far from photo A". It carries a strength: the number of
keypoints that agree on that shift (a link needs at least 8, and counts fully
from 50).

```
tool #   4054   4055   4056   4057   4058   ...
           |------1------|
           |-------2-------------|
           |-------3--------------------|
           ... 5 and 8 reach further
```

So every photo is tied to its neighbours by up to 10 links, and a stretch of
photos forms a mesh, not a single chain. A link is one measurement and can be
wrong. Several strong links that agree with each other are rarely all wrong.

## 4. Pins: what you set

A **pin** is a position you chose for one photo, by eye, by lining it up against
the photo before it *as the tool showed it at that moment*. The solve treats it
as nearly fixed: a pin weighs **10,000**, a link at most **1**.

A pin is absolute. It does not say "next to its neighbour"; it says "here". If
the neighbour later moves, the pin stays where it was.

## 5. The solve: nails and springs

Think of pins as **nails** and links as **springs**. The solve finds the
positions where the springs are least stretched, with the nails held fixed.

It then does something important. It **turns down links that disagree**, over
18 rounds, each time with less patience (`ALIGN_ROBUST_C_SCHEDULE_PX`, Cauchy
weights). By the end, a link's influence depends on how far it disagrees with
the answer:

| a link that disagrees by | keeps this much of its say |
|---|---|
| 1 film px | 90% |
| 3 film px | 50% (below this it counts as a "good link") |
| 10 film px | 8% |
| 50 film px | 0.4% |

This is what makes the solve robust to a bad link. (The equations, the weights
and when the rounds stop are in section 11.) It also decides what happens when
**two nails disagree with the springs between them**:

```
Two pins, and the links between them disagree with them by 100 px.

Plain fit: the 100 px is spread out, a little in every link.
   pin ●──┬──┬──┬──┬──┬──┬──┬──┬──┬──● pin
          (each step a bit off: a slow drift, hard to see)

What the solve does: the stretched links are turned down until they snap,
and all 100 px lands in one place.
   pin ●──┬──┬──┬──┬──┐               ┌──┬──┬──┬──┬──● pin
                      └── 100 px ─────┘
                       links here thrown out  →  a jump
```

## 6. Blocks

Blocks are not a step in the solve, and nothing chose them. The solve is one
matrix for the whole film (8,774 photos), solved all at once, 19 times over as
links are turned down. Blocks are a way of reading its answer: they are where
the turning-down of section 5 left the film in pieces.

After the solve, photos joined by good links form **blocks**. Inside a block
everything agrees. **A block is placed by the pins inside it.** A block with no
pin is placed by a weak pull toward Saturn's centre of brightness, worth 0.001
per photo.

The film is 187 blocks. Only 17 of them have five or more photos; most of the
rest are single pinned photos. Where two blocks meet, the links between them
were thrown out. That boundary is a **seam**, and a seam with links on both
sides that disagree by many px is a jump in the film. Section 11.7 says exactly
how blocks and seams are found.

## 7. Worked example: render 888→889 and 895→896

![links around render frames 884–898, as solved and with one pin removed](seam_example_888_896.png)

How to read it:
- Each horizontal line is one link, drawn from its first photo to its second, at
  the height of its disagreement with the solve.
- Blue links were kept; orange ones were thrown out. Thick lines are strong links.
- Red triangles are pins. The bands are blocks.

**Top: as rendered.** There are three blocks:
- **A** runs to render 888 and is held by pins #4046, #4049 and #4054.
- **B** is render 889–895, held by one pin, #4060 (render 890's orange photo).
  You saved it on 11-16, lined up against #4059.
- **C** is render 896 on, held by 11 pins from #4082 onward.

Across each edge of B, five or more strong links (about 100 matched features
each) agree with each other and disagree with the solve by about 50 film px. So
the film jumps about 50 px at 888→889 and again at 895→896.

**The colours of 889 come from the same seam.** Its violet photo, #4056, is in
block A and its orange photo, #4057, is in block B: 53 film px apart. The colour
step corrects at most 25 px, so it leaves them misaligned.

**Bottom: the same solve without pin #4060.** I first guessed that B was the odd
one out and that removing #4060 would fix both jumps. It doesn't. B joins A
cleanly, but the seam at 895→896 grows to about 100 film px. So the real
disagreement is between **A and C**, about 100 px across this stretch. Pin #4060
happens to split it into two jumps of about 50.

**Why the tool shows nothing.** Open #4060 and it lines up perfectly with #4059,
because they are in the same block. Every pin in A agrees with its neighbours in
A, and every pin in C with its neighbours in C. The error only exists between
blocks.

## 8. Why the review doesn't list seams

The review gives each photo at most one label:

```mermaid
flowchart TD
    Q{pinned?}
    Q -->|yes| PC{"≥2 of its links, and at least half,<br/>off by more than 25 canvas px (12.5 film px)?"}
    PC -->|yes| K1[pin_conflict]
    PC -->|no| N1[not listed]
    Q -->|no| G{good links?}
    G -->|0| K2[no_links]
    G -->|any| LG{"its block has no pin and<br/>isn't the biggest block?<br/>(labels its middle photo)"}
    LG -->|yes| K3[loose_group]
    LG -->|no| FL{1–2 good links?}
    FL -->|yes| K4[few_links]
    FL -->|no| N2[not listed]
    ST["stale pin: the photo before it<br/>moved more than 2 canvas px since you saved"] -.-> T["the tool's list"]
    K1 --> T
    K2 --> T
    K3 --> T
    K4 --> T
```

A seam is invisible to every branch:
- **The photo at a seam is usually unpinned** and has plenty of good links on its
  own side (#4057 has 5), so it lands in "not listed".
- **The pins holding each block agree with their own block**, so none of them is
  a pin conflict.
- **No branch looks at the boundary between two photos**, which is where the
  error is.
- **The tool only shows a photo against the one before it.** A pinned photo whose
  problem is with the photo *after* it looks fine. That's what happened at render
  2028 and 2116: both were on the list as pin conflicts, and you judged them
  fine.

A pinned photo slightly off from both neighbours, by 3–7 film px, is also below
the pin-conflict threshold. That is render 956, 967→968 and 1900.

## 9. Where the disagreement comes from: not yet known

The seam shows *where* pins and links disagree, not *which* is wrong. There are
three ways it can arise:

1. **A pin freezes its neighbour's placement at the time you saved it.** If that
   neighbour was itself off, the pin locks the error in, and from then on it
   agrees with its neighbour, so the tool can't show it.
2. **Some pins bridge places no link crosses,** so nothing checks them. Examples
   are a camera switch (render 884→885: narrow-angle to wide-angle, 9 hours
   apart) or a long gap. Those pins alone set the next block.
3. **The links are wrong in a consistent way** over a stretch.

This can be settled seam by seam with the same experiment as the bottom figure:
re-run the solve in memory without one side's pins, and see whether the links
close the gap cleanly or open a new one.
`scratch/render_jumps/solve_without_pin.py` does that in a few seconds,
read-only.

## 10. What this means for fixing it

- **Pinning the photo at a jump moves the jump.** A new nail at a block's edge
  doesn't move the block, because the block's own pins still hold it. The
  disagreement just lands between your new pin and the old ones.
- **Removing a pin can merge two jumps into a bigger one** (section 7), unless
  the pins on both sides agree.
- **To actually remove a jump, the pins on one side have to move** by the
  disagreement, or the links have to be wrong and be dropped. Which one it is
  needs the experiment in section 9 first.
- **What would make this workable:**
  - a "seams" list in the review (strong links thrown out between two photos);
  - a way to open any photo in the tool;
  - a what-if solve, so a pin change can be judged before it is saved.

## The 23 observations, by cause

Render frames. "Seam" means strong or weak links thrown out between two blocks,
as in section 7.

| cause | observations |
|---|---|
| seam between blocks | 884→885, 888→889, 895→896, 945→946, 966→967, 1058→1059, 1121→1122, 1882→1883, 1901→1902, 2257→2258 |
| pinned photo slightly off both neighbours (below the 25-canvas-px threshold) | 956 (in and out), 967→968, 1900 (in and out) |
| pinned photo fine against the one before it, seam to the one after | 2028→2029, 2116→2117 |
| seam inside a colour group | 889 colour, 1104 colour |
| the colour step's own alignment (a weak match moved orange ~18 film px) | 1128 colour |
| not a position problem (links agree within 1 film px) | 1037→1038: rotation, scale or the 8-hour gap |
| salient reseau blurs | 943, 940s–950s: not a pinning matter |

A film-wide scan finds the same seam signature at 15 of the 18 jumps. It also
finds it where you saw nothing, notably near closest approach (render 1133–1158).
There the links are weak (8–10 matched features) and probably wrong, so the pins
win correctly. A seam only means a visible jump when the links across it are
strong.

---

## 11. Reference: the solve in equations

Added 2026-12-19. The code is `align.solve` and `align.linear_solve`; the inputs
are built in `stages/orb_solve.py`; the constants are in `config.py`. Numbers
marked *12-17* come from the solve the 12-17 render used.

### 11.1 Unknowns

One unknown per photo: $y_i$ = (row, col), the photo's position in **rotated
canvas px**. That is the 2000-px canvas, after the photo has been rotated, so
1 film px = 2 canvas px. $y_i = 0$ is the placement the schedule gives the photo
before any solving.

Zoom and rotation are set before the solve and held fixed. Rows and columns use
the same matrix and are solved together, as two right-hand sides. They interact
only through the robust weights (11.5), which use the 2-D length of each
disagreement.

*12-17:* 8,774 photos.

### 11.2 Inputs

**Links.** For each pair of photos 1, 2, 3, 5 or 8 apart (`ALIGN_LINK_OFFSETS`),
`orb_links` turns every keypoint match into a candidate shift, under each photo's
rotation. The largest group of candidates that agree with one another wins. They
must agree within max(3, 1.5 × zoom) canvas px. The link's measurement $d_l$ is
that group's mean shift, and $n_l$ is the group's size (its *inliers*). The
largest other group, at least 4 tolerances away, is the *runner-up*, size $n'_l$.

A link is **usable** if

$$
n_l \ge 8 \quad\text{and}\quad n_l \ge 1.5\, n'_l
$$

(`ALIGN_MIN_INLIERS`, `ALIGN_MIN_INLIER_RATIO_OVER_RUNNER_UP`). Links that are
not usable are left out of the solve entirely. A usable link's **trust** is

$$
w_l = \frac{\min(n_l,\ 50)}{50}
$$

(`ALIGN_INLIER_WEIGHT_SATURATES_AT`), so it runs from 0.16 to 1.

**Pins.** $a_p$ is the position that puts the point you pinned at the canvas
centre, in the same rotated canvas px.

**Centre of brightness.** $c_i$ is the position that puts the photo's centre of
brightness (`image_cog`) at the canvas centre.

*12-17:* 41,508 usable links, 56% of them at full trust; 276 pins; a centre of
brightness for all 8,774 photos.

### 11.3 What the solve minimises

$$
E(y) = \sum_{\text{links } l = (i,j)} w_l\, r_l\, \lVert y_j - y_i - d_l \rVert^2
\;+\; W \sum_{\text{pins } p} \lVert y_p - a_p \rVert^2
\;+\; \lambda \sum_i \lVert y_i - c_i \rVert^2
\;+\; \varepsilon \sum_i \lVert y_i \rVert^2
$$

| symbol | what it is | value | config |
|---|---|---|---|
| $w_l$ | a link's trust, from its inliers | 0.16–1 | `ALIGN_INLIER_WEIGHT_SATURATES_AT` = 50 |
| $r_l$ | a link's robust weight, from how far it disagrees (11.5) | 0–1 | `ALIGN_ROBUST_C_SCHEDULE_PX` |
| $W$ | pin weight | 10,000 | `ALIGN_PIN_WEIGHT` |
| $\lambda$ | pull toward the centre of brightness | 0.001 | `ALIGN_COG_LAMBDA` |
| $\varepsilon$ | pull toward the schedule's placement | 0.00000001 | `ALIGN_RIDGE` |

What the sizes mean in practice:

- **A pin is effectively exact.** A pin gives way by roughly (the total weight of
  the links pulling on it ÷ $W$) × their disagreement. Ten full-trust links
  disagreeing by 100 px move it about 0.1 px. *12-17:* no pin sits more than
  0.003 canvas px from where you put it.
- **The centre-of-brightness pull only matters where nothing else does.** For one
  photo, 0.001 is nothing next to a link's weight of up to 1. It adds up over a
  block with no pin, which ends up placed mostly where its photos' centres of
  brightness are on average. A 500-photo block with no pin feels a total pull of
  500 × 0.001 = 0.5, about half of one link.
- **The last term does nothing visible.** It keeps the system solvable for a photo
  with no link, no pin and no centre of brightness, which would then sit at the
  schedule's placement. Every photo currently has a centre of brightness.

### 11.4 The equations the code solves

Setting the derivative of $E$ to zero gives one linear system for the whole film:

$$
M\,y = b, \qquad M = L + W P + \lambda C + \varepsilon I
$$

- $L$ is the links' weighted graph Laplacian. Each link $l = (i, j)$, with
  combined weight $u_l = w_l\, r_l$, adds $u_l$ to $M_{ii}$ and $M_{jj}$ and
  subtracts $u_l$ from $M_{ij}$ and $M_{ji}$.
- $P$ and $C$ are diagonal: 1 for a photo with a pin ($P$) or a centre of
  brightness ($C$), otherwise 0.
- Row $i$ of $b$ is: $+u_l d_l$ for each link that ends at photo $i$,
  $-u_l d_l$ for each link that starts there, plus $W a_i$ if it is pinned, plus
  $\lambda c_i$ if it has a centre of brightness.

$M$ is 8,774 × 8,774 and sparse: each row has the photo itself plus up to 10
links (5 forward, 5 back). $b$ has two columns, row and col.
`scipy.sparse.linalg.spsolve` solves it in one go. Every photo, link and pin is in
this one system; nothing is solved in pieces.

### 11.5 Turning links down

After each solve, every link's disagreement with the answer is

$$
e_l = \lVert y_j - y_i - d_l \rVert \quad \text{(canvas px)}
$$

and its robust weight for the next solve is

$$
r_l = \frac{1}{1 + (e_l / c)^2}
$$

where $c$ is the current *scale*. This is iteratively reweighted least squares
for the Cauchy loss. In effect each link's squared term
$e_l^2$ is replaced by $c^2\log\!\left(1 + e_l^2 / c^2\right)$, which
grows like a square for small $e$ and only like a logarithm for large $e$.

**The spring picture.** The pull a link exerts is its weight times its stretch:

$$
\text{pull}_l = w_l\, \frac{e_l}{1 + (e_l / c)^2}
$$

This grows with the stretch up to $e = c$ and then *falls*. A link stretched past
$c$ pulls less the further it is stretched, like a spring that weakens as it is
pulled until it gives way. That is why a disagreement does not stay spread out
once $c$ is small: links stretched past $c$ give up, and the rest go back to
agreeing.

**The schedule.** $c$ steps through 200, 100, 50, 25, 12 and 6 canvas px (100 down
to 3 film px), three solves at each (`ALIGN_ROBUST_ROUNDS_PER_C`):

```
solve 1        every r = 1: a plain weighted fit
solves 2–4     r from the previous answer, c = 200
solves 5–7     c = 100
solves 8–10    c = 50
solves 11–13   c = 25
solves 14–16   c = 12
solves 17–19   c = 6
```

It starts wide on purpose. Starting tight would let the first answer, which every
bad link has pulled on, decide which links count as bad. The table in section 5
gives $r$ at the final $c = 6$, in film px.

### 11.6 When it stops

**After 19 solves, always.** There is no test for whether the answer has settled.

The weights are then worked out once more from the last answer, at $c = 6$, and
stored. A link is **good** if that final weight is over 0.5
(`ALIGN_GOOD_LINK_WEIGHT`). At $c = 6$ that means

$$
r_l > 0.5 \iff e_l < 6 \text{ canvas px (3 film px)}.
$$

**Measured on 12-17: it had not settled when it stopped.** At every scale, some
photos were still moving in the third solve:

| scale $c$ (canvas px) | photos moving > 1 canvas px in its 3rd solve | largest move (canvas px) |
|---|---|---|
| 200 | 61 | 18 |
| 100 | 75 | 38 |
| 50 | 424 | 55 |
| 25 | 482 | 9 |
| 12 | 567 | 14 |
| 6 | 1,223 | 12 |

Nearly all of the photos still moving at the end are in three long stretches with
almost no pins:

| tool # | render frames | pins |
|---|---|---|
| #2180–2693 | 509–611 | 1 |
| #3547–4042 | 783–884 | 0 |
| #5501–5692 | 1981–2027 | 1 |

Run on at $c = 6$, it settles after about 30 more solves (no photo then moves
0.01 px). By then 2,504 photos are more than 2 canvas px from where they were
rendered, 595 more than 10, at most 30 canvas px (15 film px). Mostly that is a
slow drift. But at about eight places in the render, the step between two
neighbouring photos changes by 3–23 film px; one is between render 884 and 885
(by 7). Whether the settled
answer is better is not checked. It has fewer links off by more than 6 canvas px
(583, against 616) but more off by more than 25 (283, against 220).

### 11.7 How blocks and seams are found

These are two different things.

**Blocks** are stored in `orb_solve.component` and computed by `align.review`.
Make a graph with one node per photo and one edge per good link (final
$r_l > 0.5$). A block is a connected component of that graph
(`scipy.sparse.csgraph.connected_components`). That is the whole definition: it
does not look at film order. Links reach up to 8 photos ahead, so a block can skip
photos and two blocks can interleave. Block 12 (#4259–4260) sits inside block
11's range (#4228–4293). When this note says a block "ends", it means the block
number changes from one photo to the next.

The review uses blocks only for `loose_group`. The bands in the section 7 figure
apply the same rule to the photos shown.

**Seams** come from `scratch/render_jumps/seams.py`, which is not part of the
pipeline. For each boundary between consecutive photos #k and #k+1:

1. Take every usable link that spans it, from a photo at or before #k to one
   after it. Up to 19 links cross each boundary (1 + 2 + 3 + 5 + 8: a link of
   offset $o$ can start at any of the $o$ photos before the boundary).
2. Look up each link's disagreement $e_l$ in the stored solve.
3. Call the boundary a seam if at least 2 links cross it and the **median** of
   their $e_l$ is at least $T$.
4. Map the seam to render frames: the two consecutive render frames whose
   photos lie on either side of #k. Neighbouring seam boundaries can map to the
   same pair.

```
tool #       k-2    k-1     k   ┆  k+1    k+2
                                ┆
offset 1                    ●───┼───●
offset 2             ●──────────┼───●
                            ●───┼──────────●
offset 3      ●─────────────────┼───●
              ...               ┆
                           boundary k
```

With $T$ = 10 canvas px (5 film px) this finds 15 of the 18 jumps you logged. It
finds 16 with $T$ = 6 and 11 with $T$ = 25.

It uses the median of the crossing links rather than "the block number changes"
for three reasons:

- A change of block says only that no good link joins the two sides, not how far
  apart they are.
- Interleaved blocks make "where the block changes" ambiguous.
- If the links are right, the median disagreement is roughly the size of the jump
  you see, and one wrong link can't set it off on its own.

---

## 12. Record: 22 pins dropped on 2026-12-19

**What.** 22 pins were deleted from `register_override`, chosen by an in-memory
search (`scratch/render_jumps/pin_drop_search.py`). The search dropped a block's
pins only if the film's total jump size went down. Jump size was measured
between the two render frames' own photos, through the link between them.

| tool # | render | why |
|---|---|---|
| #4082, 4134, 4151, 4164, 4167, 4176, 4193, 4194, 4197, 4211, 4226 | 896–945 | with the next row, the odd group behind 888→889, 895→896, 945→946, 966→967 |
| #4229, 4246, 4249, 4289, 4290, 4291, 4293 | 946–966 | (with the row above) |
| #4060 | 890 | an island once the rows above were dropped |
| #4259, 4260 | 956 | an island: 955→956, 956→957 |
| #5693 | 2028 | 2028→2029 |

Nine of them also set a rotation. Without them, `rotation_fix` supplies most of
it: rotations change by at most 0.9°, and `orb_links` re-measured 87 links.

**How.** `scratch/render_jumps/drop_pins.py` ran one `DELETE FROM register_override
WHERE product_id IN (…22 products…)` in a transaction that rolls back unless exactly
22 rows go (278 → 256). Then `inv orb-solve` and `inv export-overrides`. The same
steps were run first on a copy of the database. The real result is identical to
the copy's to 0 px.

**Result** (film px, as rendered → after): 888→889 53 → 4, 895→896 48 → 1,
945→946 58 → 0.5, 966→967 54 → 4, 2028→2029 27 → 0.2, 955/956 6–7 → ~1, and
render 889's colours 53 → 1. Outside closest approach, render steps over 10 px
go from 12 to 7. No new jumps. Saturn drifts by up to 93 px over render 889–966.
Unchanged: 884→885, 1058→1059, 1882→1883, 1900→1902, 2116→2117, 2257→2258 and
closest approach.

**Undo.** `inv import-overrides --path turns/50/dropped_pins_20261219.json` puts
the 22 back exactly (tested on a copy). Then run `inv orb-solve`. A full snapshot
of all 278 pins from just before the drop is in
`scratch/render_jumps/register_overrides_before_drop_20261219.json`.
