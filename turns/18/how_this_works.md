# How registration works — a reading guide

> **Superseded by turn 19. Do not read this as a description of the code.**
> Turn 19 removed holding, the blind-frame counter, the reseed and the
> cadence-gap rule; went to 1 canvas px per working px with a per-pair array
> size; made the peak search global with agreement selecting among candidates;
> dropped the global Hann window; changed the chain-break rule; and fixed the
> sign bug in `agreement` (`KI-31`) that §10 below was unknowingly measuring the
> consequences of. `SPEC.md` § *Frame-to-frame registration* describes the
> current code. This file is kept as the frozen record of turn 18.

Written to be read next to the code. Everything here was checked against the
files as they stand, not recalled. Where the code has a problem I have said so
rather than described the intent.

**Files.** `src/voyager_flyby/register.py` (the maths), 
`src/voyager_flyby/stages/register.py` (the stage), `src/voyager_flyby/config.py`
(the dials, all prefixed `REGISTER_`), `src/voyager_flyby/export.py` around
line 514 (where the answer is consumed), `tests/test_register.py`.


## 1. Where it sits

Registration is the last stage before the untracked export. It does **one
thing**: it produces a per-frame `(drow, dcol)` correction to the point that
lands at the canvas centre. Everything else about a frame — how much it is
magnified, how it is rotated, which camera it comes from, how it is stretched —
was decided upstream and is untouched.

```mermaid
flowchart TD
    ingest["ingest<br/><i>image_metadata</i> + pickled float32 frames"]
    qc["qc<br/>sets is_used"]
    spice["spice<br/><i>spice_geometry</i>: predicted Saturn row/col/radius,<br/>pole angle, plate scale"]
    cog["cog<br/><i>image_cog</i>: intensity-weighted centroid"]
    norm["normalize<br/><i>histogram_norm</i>: p01/p99 per frame"]
    scaled["saturn_centered_scaled<br/><i>zoom</i>, <i>rotation_deg</i>,<br/><i>center_row/col</i>, <i>centering</i>"]
    reg["<b>register</b><br/><i>drow/dcol</i> — the correction"]
    exp["export<br/>crop → resample by zoom → rotate → paste → PNG → ffmpeg"]

    ingest --> qc --> spice --> scaled --> reg --> exp
    ingest --> cog --> reg
    qc --> norm --> exp
    scaled --> exp
    spice --> reg
```

The export applies it with **no branching**, in SQL:

```sql
center_row + COALESCE(register.drow, 0.0) AS center_row
center_col + COALESCE(register.dcol, 0.0) AS center_col
```

That is the entire integration. A frame with no `register` row renders exactly as
it did before registration existed, which is why a failure here can never be
worse than not having it.

**Why in the export's query and not written back into `saturn_centered_scaled`:**
`register` reads the schedule (it needs `zoom` and `center_row/col`), so if the
schedule also read the correction the two stages would depend on each other. The
export reads both, and the dependency stays one-way.


## 2. The idea, in one paragraph

Each frame is aligned to **the frame before it** by correlation, so consecutive
frames match by construction. That is where smoothness comes from, and it
survives a mediocre correlation: a wrong-but-consistent alignment still looks
smooth, it just drifts. The drift is then bled off by pulling the frame's
brightness centre of gravity slowly back toward the centre of the canvas. SPICE
seeds the chain and provides each frame's starting guess; it does **not** define
each frame's position, because measured over 120 consecutive narrow-angle pairs
its own frame-to-frame disagreement has a p90 of 40 px and a max of 81 on a
205 px Saturn.


## 3. Coordinate systems — read this before the code

Three coordinate systems are in play and mixing them up is the easiest way to
misread this module.

| space | size | what it is |
|---|---|---|
| **source** | 1000 × 1000 | the GEOMED frame as ingested; `spice_geometry.saturn_row/col` and `image_cog.cog_row/col` live here |
| **canvas** | 2000 × 2000 | the output frame. A source pixel maps to `zoom` canvas pixels |
| **working** | `REGISTER_WORK_PX` = 320 | where correlation happens. One working pixel is `REGISTER_CANVAS_PER_WORK_PX` = 4 canvas pixels, **always**, for every frame |

The working space is the trick that makes this design work. Because one working
pixel is a fixed number of *canvas* pixels regardless of camera or zoom:

- the measured shift comes out in canvas pixels — the units the eye sees;
- the 7.5× narrow/wide plate-scale gap disappears, because the scale schedule
  already resamples both cameras to a common output scale. **The camera change
  is not a break in the chain.**

The stage carries its running offset in **canvas** pixels, and converts on the
way out:

```python
drow = offset[0] / zoom     # source px, what the export adds to center_row
canvas_drow = offset[0]     # canvas px, stored for inspection
```


## 4. Module structure

```mermaid
classDiagram
    class register_py["register.py — pure maths"] {
        +working_patch(image, zoom, row, col) (patch, valid)
        +prepare_working(patch, valid) ndarray
        +correlate(a, b, max_shift) (drow, dcol, peak)
        +agreement(a, b, drow, dcol) float
        +measure_chain_step(...) PairShift
        +drag_alpha(halflife_s, fps) float
        -extract_patch(image, row, col, size)
        -_boxblur(a, k)
        -_subpixel(surface, r, c)
    }
    class PairShift {
        +float drow
        +float dcol
        +float peak
        +float agreement
        +bool ok
        +str reason
    }
    class RegisterStage {
        +str name = "register"
        +tuple depends_on
        +Path images_dir
        +frames(conn) list~dict~
        +run(conn) None
    }
    register_py --> PairShift : returns
    RegisterStage --> register_py : uses
```

`register.py` imports only numpy, PIL and `config` — no database, no SPICE — so
it unit-tests without fixtures, the same convention as `spice_geom`,
`scale_schedule`, `stretch` and `pointing_check`.

**Leftovers from the previous attempt, still in the file.** Do not read these as
part of the current design; they belong to turn 17's residual-and-high-pass
approach and should be deleted:

| symbol | status |
|---|---|
| `smooth_correction` | referenced **nowhere** — fully dead |
| `prepare` | called by **tests only** (`tests/test_register.py` lines 43, 114, 128–135), never by the stage. The live path is `prepare_working` |
| `PairShift.peak` | populated but never read for any decision |

`extract_patch` *is* live — `working_patch` calls it at line 233.

The two `prepare` variants differ in a way that matters if you compare them:
`prepare` applies an **absolute** pedestal floor and a plain Hann window;
`prepare_working` normalises first and then rejects in normalised units, and
apodises by the validity mask. The second is a fix for the first — an absolute
floor discards an entire frame that carries a genuine DC offset.


## 5. What happens to one frame

```mermaid
flowchart TD
    A["frame i from export.select_frames<br/>(camera rule, filter rule, dwell cut already applied)"]
    B{"chain_breaks(prev, this)?<br/>crosses the dwell window"}
    C["<b>seeded</b><br/>offset = 0, new chain_id"]
    D{"time gap ≤ REGISTER_MAX_GAP_MINUTES?"}
    E["measure_chain_step(prev, this)"]
    F{"agreement ≥ REGISTER_MIN_AGREEMENT?"}
    G["<b>chained</b><br/>offset = prev_offset − shift<br/>blind = 0"]
    H["<b>held</b><br/>offset = prev_offset<br/>blind += 1"]
    I{"blind > REGISTER_MAX_BLIND_FRAMES?"}
    J["<b>reseeded</b><br/>offset = 0, new chain_id"]
    K["<b>the drag</b><br/>target = (cog − center) × zoom<br/>offset += α × (target − offset)"]
    L["write row; offset becomes the next frame's starting state"]

    A --> B
    B -- yes --> C --> K
    B -- no --> D
    D -- no --> H
    D -- yes --> E --> F
    F -- yes --> G --> K
    F -- no --> H --> I
    I -- yes --> J --> K
    I -- no --> K
    K --> L
```

Note that **the drag runs on every path**, including held and seeded frames.
That is deliberate: a held offset is still being pulled toward the centre of
gravity, so it cannot run away, which is what makes "hold" safe as the response
to a failed correlation. Resetting to SPICE on each failure is what made the
previous attempt jumpy.


## 6. Inside `measure_chain_step`

```mermaid
flowchart LR
    subgraph each["for each of the two frames"]
        P1["working_patch<br/>crop WORK×CANVAS_PER_WORK/zoom source px<br/>around the chained centre"]
        P2["mark invalid:<br/>outside frame, and <b>exact zeros</b><br/>(GEOMA barrel padding)"]
        P3["resample to 320×320<br/>→ common angular scale"]
        P4["prepare_working:<br/>subtract median, divide by robust scale"]
        P5["reject below −REGISTER_DROPOUT_SIGMA<br/>(dropout bands, KI-25/29)"]
        P6["apodise: Hann × blurred validity mask"]
        P1 --> P2 --> P3 --> P4 --> P5 --> P6
    end
    P6 --> C1["phase-correlate,<br/>search bounded to<br/>REGISTER_MAX_SEARCH_WORK_PX"]
    C1 --> C2["parabolic sub-pixel fit"]
    C2 --> C3["agreement = correlation coefficient<br/>at the claimed shift"]
    C3 --> C4["× REGISTER_CANVAS_PER_WORK_PX<br/>→ canvas px"]
```

Five details, each answering a measured failure:

**Normalise before rejecting.** `prepare_working` divides by the robust scale
*first*, then rejects anything below `−REGISTER_DROPOUT_SIGMA` in those
normalised units. An absolute floor would throw away an entire frame carrying a
genuine DC pedestal — exactly the brightness sensitivity this is supposed to be
free of. A dropout band sits many robust deviations below the local sky whatever
the pedestal is.

**Apodise by the validity mask, not just the patch edge.** GEOMA pads every frame
with exact zeros in a barrel shape, giving a 100%-contrast boundary at
*identical coordinates in every frame*. Raw phase correlation locks onto it and
confidently reports **zero motion**. Measured on real frames: a peak of 0.068 at
(0,0) against 0.033 for the true shift. Cropping does not fix it; a window does.
At zoom < 1 the source frame is smaller than the working patch, so that boundary
sits *inside* the patch where a plain Hann window would not reach it — hence the
blurred-validity taper.

**Exact zero marks the padding.** `working_patch` does `valid &= (patch != 0.0)`.
Sky is noisy about zero; the padding is exactly zero. Same test `bands.py` uses.

**Agreement, not peak height, is the confidence.** Peak strength lies: a
zero-lock scored 3.88 peak-to-next while missing 137 px of real motion.
Bidirectional consistency is worse than useless — the reversed phase-correlation
surface is the exact point reflection of the forward one, so the peaks always
negate; two pure-noise frames passed that check with a disagreement of 0.0.

**The patch follows the chain, not SPICE.** The centre passed in is
`center_row + offset/zoom`, i.e. where we actually intend to put the frame. With
SPICE off by 40 px at the p90, cutting around the prediction would let the error
being measured push Saturn away from the patch centre.


## 7. The chain and the drag, as equations

With `e` the running offset in canvas pixels, `r` the measured shift, `c` the
centre of gravity, `p` the SPICE centre and `z` the zoom:

```
chained:   e_i = e_{i-1} − r_i
held:      e_i = e_{i-1}
seeded:    e_i = 0

then, always:
           α      = 1 − 2^(−1 / (REGISTER_DRAG_HALFLIFE_S × EXPORT_FRAMERATE))
           target = (c_i − p_i) × z_i
           e_i   ← e_i + α × (target − e_i)

stored:    drow = e_i / z_i        (source px, added to center_row by the export)
```

At the default half-life of 1.0 s and 30 fps, **α = 0.0228** — the offset closes
2.3% of the distance to the centre of gravity each frame, halving it in 30
frames.

The sign in the chained line is easy to get wrong and is pinned by
`test_the_sign_convention_is_what_the_stage_assumes`: `correlate(a, b)` returns
the **negative** of b's content shift, so a frame's offset is the previous one's
*minus* the measured residual. A sign error here would double the jitter while
still looking like a plausible number in the table.


## 8. What lands in the database

`register`, one row per **rendered** frame (not per `is_used` frame — the chain
runs over `export.select_frames`, so the camera rule, the filter exclusions and
the dwell cut all apply):

| column | space | meaning |
|---|---|---|
| `drow`, `dcol` | source px | **what the export adds.** `canvas_d* / zoom` |
| `canvas_drow`, `canvas_dcol` | canvas px | the running offset itself |
| `shift_drow`, `shift_dcol` | canvas px | this frame's raw measured step; NULL when held |
| `agreement` | — | correlation coefficient at the chosen shift; NULL if the gap rule fired |
| `zoom_used` | — | the zoom this frame was measured at |
| `chain_id` | — | increments on every seed or reseed |
| `blind_frames` | — | consecutive holds so far |
| `status` | — | `seeded` \| `chained` \| `held` \| `reseeded` |

`agreement IS NULL AND status = 'held'` means the **time gap** rule fired;
`agreement IS NOT NULL AND status = 'held'` means the correlation was too weak.
That distinction is how §10's diagnosis was made.


## 9. Config

| dial | value | what it does |
|---|---|---|
| `REGISTER_WORK_PX` | 320 | correlation array size |
| `REGISTER_CANVAS_PER_WORK_PX` | 4.0 | canvas px per working px — sets the angular scale |
| `REGISTER_MAX_SEARCH_WORK_PX` | 40 | ±160 canvas px search |
| `REGISTER_MIN_VALID_PX` | 3000 | of 102,400; below this the patch is mostly nothing |
| `REGISTER_MIN_AGREEMENT` | 0.25 | accept/hold threshold |
| `REGISTER_DROPOUT_SIGMA` | 8.0 | reject below this many robust deviations |
| `REGISTER_DRAG_HALFLIFE_S` | 1.0 | **the drag rate**, in seconds of finished video |
| `REGISTER_MAX_BLIND_FRAMES` | 20 | consecutive holds before reseeding |
| `REGISTER_MAX_GAP_MINUTES` | 45.0 | beyond this, hold without measuring |

Changing any of these means `DROP TABLE register`, clear its `pipeline_state`
rows, and re-run — the stage is resumable, so it will not redo committed frames
otherwise. There are no migrations in this repo by design.


## 10. What is wrong with it now

Measured on `output/export_saturn_stabilized_20260827_050008`. Frame-to-frame
movement of Saturn, in canvas px:

| segment | before | after | held frames |
|---|---|---|---|
| departure NA | median 13.9, p90 32.6 | **median 3.1, p90 6.0** | **2%** |
| approach NA | median 11.3, p90 41.9 | median 4.4, p90 36.3 | 30% |
| mid WA (zoom 4.6) | median 25.1 | median 30.3 | 28% |

**The whole story is the held-frame rate.** Where the chain runs unbroken it does
what it is supposed to; a held frame is not aligned to anything and shows its
full original jitter, amplified by the zoom.

Of 1,349 holds:

- **893 are the time-gap rule** — frames more than 45 minutes apart. I set that
  limit defensively without ever measuring whether correlation actually fails
  across such a gap. This is the first thing to look at.
- 456 are genuinely weak correlations, median agreement 0.05. Lowering the
  threshold would not rescue them: only 16% clear even 0.20.

Held frames by regime: A 21.3%, B 27.5%, C 3.0%, D 4.8%.

**Other candidates worth considering while reading:**

- **The drag may be injecting motion.** The centre of gravity sits 0.4–1.0 Saturn
  radii from SPICE's centre and it moves as the filter changes, frame to frame.
  The drag applies `α × (target − offset)` every frame, so a jittery target
  injects `0.0228 ×` its jitter. Small in principle; unverified in practice. The
  test to write is: how much does `target` change between adjacent frames?
- **The offset is large.** Median 130 canvas px from SPICE, max 600. A steady
  offset is invisible, but that is bigger than the equilibrium the CoG distance
  alone would explain, which suggests the chain drifts faster than the drag
  recovers.
- **`REGISTER_CANVAS_PER_WORK_PX = 4` may be too coarse.** One working pixel is
  4 canvas pixels; sub-pixel fitting recovers fractions of that, but the quantum
  is larger than the residual we are chasing.


## 11. How to poke at it

```bash
# the census that matters
uv run python -c "
import sqlite3, collections
c=sqlite3.connect('data/cache/voyager_cache.sqlite')
print(collections.Counter(r[0] for r in c.execute('SELECT status FROM register')))"

# why frames were held
uv run python -c "
import sqlite3; c=sqlite3.connect('data/cache/voyager_cache.sqlite')
print('gap :', c.execute(\"SELECT COUNT(*) FROM register WHERE status='held' AND agreement IS NULL\").fetchone()[0])
print('weak:', c.execute(\"SELECT COUNT(*) FROM register WHERE status='held' AND agreement IS NOT NULL\").fetchone()[0])"

# re-run after changing a dial
uv run python -c "
import sqlite3; c=sqlite3.connect('data/cache/voyager_cache.sqlite')
c.execute('DROP TABLE IF EXISTS register')
c.execute(\"DELETE FROM pipeline_state WHERE stage='register'\"); c.commit()"
uv run inv register       # ~10 min; resumable, so re-invoke if interrupted
uv run inv export --name saturn_stabilized
```

The stage takes about ten minutes over 9,168 frames and commits every 200, so
an interrupted run resumes from the last committed frame with its chain state
read back out of the table. The render is ~38 minutes plus encode.


## 12. Related reading

- `turns/18/brief.md` — the design and why it is this shape; §5 is the
  post-mortem of the previous attempt.
- `turns/18/plan.md` — the build, including the verification that was intended.
- `turns/17/brief.md` §8 — the three measurements that shaped the preprocessing:
  the frame-boundary lock, the filter-dissimilarity risk, and the fact that
  naive phase correlation is worse than doing nothing.
- `KNOWN_ISSUES.md` — `KI-5` (pointing error; **its "~11 px" is a median and the
  tail is what matters**), `KI-6` (the centre of gravity is a biased estimator of
  Saturn's centre, which the slow drag is meant to tolerate), `KI-18` (the reseau
  grid, which turned out *not* to be the correlator's main trap).
