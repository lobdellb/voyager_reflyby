# Turn 29 — plan

Builds `brief.md`'s experiment: for each of turn 27's 5,184 configurations,
render a predicted/true pair differing by a known random translation, run
`register.select_shift` unmodified, score recovery, write one annotated PNG
and one CSV row per configuration, plus a short summary.


## 1. Config — `src/voyager_flyby/config.py`

```python
# --------------------------------------------------------------------------
# Synthetic translation-recovery validation (turn 29) -- no pipeline
# --------------------------------------------------------------------------

# Injected translation range, px, uniform and independent per axis --
# "significant" relative to SYNTH_PANE_PX (640): about 31% of the frame per
# axis, without guaranteeing every case pushes Saturn fully off-canvas.
SYNTH_TRANSLATION_MAX_PX = 200.0

# Fixed seed so a re-run reproduces the same injected translations exactly.
SYNTH_TRANSLATION_SEED = 20260923
```


## 2. `src/voyager_flyby/synth_translation_detect.py` — new module

### 2.1 Injecting a known translation

```python
def translated_row(row: dict, dr: float, dc: float) -> dict:
    """A copy of `row` with the canvas re-centered by (dr, dc) px -- the
    same "predicted vs. true center" mechanism turns 25-27 already use for
    pointing offset, applied here to an *unknown-to-the-detector* shift
    instead of a swept parameter."""
    out = dict(row)
    out["saturn_row"] = row["saturn_row"] + dr
    out["saturn_col"] = row["saturn_col"] + dc
    return out
```

**Sign convention is not asserted here — it's pinned by the round-trip test
in SS4** before this is trusted for the full run. Whichever sign
`camera_rays`' `saturn_row - pane_px/2 + cc` convention implies, the test
confirms `detect_translation` recovers exactly the `(dr, dc)` passed to this
function; if the test shows the detector reports the negation, `dr, dc` get
negated once, here, with the test as the record of why — not worked out on
paper and trusted.

### 2.2 The detector

```python
def to_gray(img: Image.Image) -> np.ndarray:
    return np.asarray(img.convert("L"), dtype=np.float32)


def detect_translation(predicted: np.ndarray, true: np.ndarray) -> register.PairShift:
    """register.select_shift, called directly -- both arrays are already
    full-canvas, fixed-size renders, not a raw source frame needing
    working_patch's extraction/zoom logic, so prepare_working is called on
    each directly with an all-valid mask (nothing in a synthetic render is
    GEOMA-padded or missing data)."""
    valid = np.ones_like(predicted)
    a = register.prepare_working(predicted, valid)
    b = register.prepare_working(true, valid)
    return register.select_shift(a, b)  # no anchor -- brief.md SS2
```

### 2.3 One configuration

```python
def run_one(params: dict, rng: np.random.Generator, pane_px: int) -> dict:
    row = synth_sweep.synthetic_row(
        params["distance_frac"], params["inclination_deg"], params["azimuth_deg"],
        params["roll_deg"], params["offset_row_frac"], params["offset_col_frac"],
        params["sun_elevation_deg"], pane_px,
    )
    dr, dc = rng.uniform(-config.SYNTH_TRANSLATION_MAX_PX, config.SYNTH_TRANSLATION_MAX_PX, size=2)

    predicted_img = synth_render.render_synthetic_pane(row, pane_px)
    true_img = synth_render.render_synthetic_pane(translated_row(row, dr, dc), pane_px)

    shift = detect_translation(to_gray(predicted_img), to_gray(true_img))

    return dict(
        **params,
        true_dr=dr, true_dc=dc,
        detected_dr=shift.drow, detected_dc=shift.dcol,
        error_dr=shift.drow - dr, error_dc=shift.dcol - dc,
        error_px=math.hypot(shift.drow - dr, shift.dcol - dc),
        agreement=shift.agreement, ok=shift.ok, reason=shift.reason, rank=shift.rank,
        predicted_img=predicted_img, true_img=true_img,
    )
```

### 2.4 Annotation

One composite per configuration, same visual family as `synth_sweep`'s
captions (blue text) plus a second line in **red for the error** so a bad
recovery is visually obvious while scrolling, not just a number in the CSV:

```python
def annotate(result: dict, pane_px: int) -> Image.Image:
    sheet = synth_render.compose_side_by_side(
        result["predicted_img"], result["true_img"], pane_px,
        caption=f"true=({result['true_dr']:+.1f},{result['true_dc']:+.1f})"
        f"  detected=({result['detected_dr']:+.1f},{result['detected_dc']:+.1f})"
        f"  agree={result['agreement']:.2f}",
    )
    d = ImageDraw.Draw(sheet)
    error_line = f"error={result['error_px']:.1f}px  ok={result['ok']}  {result['reason']}"
    d.text((6, pane_px + 18), error_line, fill=(255, 80, 80))
    return sheet
```

`compose_side_by_side`'s existing caption bar already reused; the error line
is appended below it rather than duplicating the two-pane layout logic.

### 2.5 Orchestration

```python
def run(out_dir: Path, pane_px: int | None = None) -> Path:
    pane_px = pane_px if pane_px is not None else config.SYNTH_PANE_PX
    rng = np.random.default_rng(config.SYNTH_TRANSLATION_SEED)
    combos = synth_sweep.grid()

    images_dir = out_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for n, params in enumerate(combos, 1):
        result = run_one(params, rng, pane_px)
        fname = synth_sweep.filename_for(params)
        annotate(result, pane_px).save(images_dir / fname)
        row = {k: v for k, v in result.items() if k not in ("predicted_img", "true_img")}
        row["filename"] = fname
        rows.append(row)
        if n % 200 == 0 or n == len(combos):
            print(f"[synth-translation-detect] {n}/{len(combos)}")

    _write_csv(out_dir / "results.csv", rows)
    _write_summary(out_dir / "summary.txt", rows)
    print(f"[synth-translation-detect] {len(combos)} configurations -> {out_dir}")
    return out_dir
```

`_write_csv` writes every field in `rows[0]`'s key order as columns (the
seven original parameters, `true_dr/dc`, `detected_dr/dc`, `error_dr/dc`,
`error_px`, `agreement`, `ok`, `reason`, `rank`, `filename`) — the "figure
out in what cases it's messing up" table.

`_write_summary` — count, count `ok`, and among `ok` rows: median/p90/max
`error_px` and the fraction under a few round thresholds (1px, 5px, 20px) —
aggregate only, not a per-parameter breakdown (`brief.md` SS2's call: that
slicing is exactly what `results.csv` is for).


## 3. Task — `tasks.py`

```python
@task(name="synth-translation-detect")
def synth_translation_detect(c, out=None, pane_px=None):
    """Validate register.select_shift's translation recovery against known
    ground truth, across turn 27's whole 5,184-configuration grid (turn 29).

    No real frame, no database. Writes
    output/synth_translation_detect/{images,results.csv,summary.txt}.
    """
    from pathlib import Path

    from voyager_flyby import config
    from voyager_flyby import synth_translation_detect as detect

    out_dir = Path(out) if out else config.REPO_ROOT / "output/synth_translation_detect"
    detect.run(out_dir, pane_px=int(pane_px) if pane_px is not None else None)
```


## 4. Tests — `tests/test_synth_translation_detect.py`

- **`test_translated_row_and_detect_recover_a_known_shift_with_the_right_sign`**
  — the sign-settling test named in `brief.md` SS2: build one `row` via
  `synth_sweep.synthetic_row` at a well-framed, low-truncation configuration
  (large distance fraction like 1.0, zero pointing offset, moderate
  inclination), inject a **known** `(dr, dc)` (e.g. `(30.0, -20.0)`, well
  inside the frame), run `detect_translation`, and assert the recovered
  `(drow, dcol)` matches `(dr, dc)` — not `(-dr, -dc)` — within a couple of
  px. This is what actually decides whether SS2.1's `translated_row` needs a
  sign flip, before the full run trusts it.
- **`test_zero_translation_recovers_near_zero`** — `dr = dc = 0`; recovered
  shift within a px or so of zero, `ok=True`, `agreement` reasonably high —
  the easiest possible case, worth its own explicit check.
- **`test_detect_translation_reports_failure_not_a_wrong_answer_when_empty`**
  — a `true` image translated far enough off-canvas to be entirely black
  (e.g. a small/already-offset configuration plus the full
  `SYNTH_TRANSLATION_MAX_PX`); assert `ok=False`, not a confidently wrong
  small number — `select_shift`'s own "no usable pixels" path, exercised
  through this module rather than assumed to still apply.
- **`test_annotate_includes_the_error_line`** — "test the path": build a
  `result` dict directly, call `annotate`, assert the composed image's
  height matches `compose_side_by_side`'s pane height plus the extra error
  line (not silently clipped), and that a red pixel exists in that row
  (color actually applied, not just text drawn with the wrong fill).
- Full suite green (`inv test`) before the real run.


## 5. Documentation

- **`SPEC.md`**: a short paragraph next to `synth-sweep`'s description,
  covering `inv synth-translation-detect` — what it validates, that it's
  synthetic-vs-synthetic (not a real-frame test), and where results land.
  Add to the task inventory.
- No new `KNOWN_ISSUES.md` entry expected unless the run itself surfaces a
  real, previously-unknown limitation (e.g. a systematic bias, not just
  "large offsets on tiny Saturn sometimes fail," which is an expected,
  already-anticipated outcome, not a new compromise) — decided after
  looking at the actual summary, not pre-declared.


## 6. Run

1. Implement SS1-SS4, tests green (**the sign test especially — do not
   proceed to the full run until it passes**), `inv lint` clean.
2. Smoke-test a small slice (a handful of configurations spanning easy and
   hard cases) before the full 5,184, same discipline as turns 27/28.
3. Full `inv synth-translation-detect`. Report actual wall time, the
   summary's aggregate numbers, and — since this is a validation, not a
   generation exercise — an honest read of whether the results actually
   support "this works," not just that the job completed.
4. Spot-check a few annotated images at the extremes (best agreement, worst
   agreement, an `ok=False` case) to confirm the error line and captions
   are readable and match the CSV.


## 7. Not in scope

- Any change to `register.py` itself.
- Image realism/noise/domain randomization (`brief.md` SS3).
- Rotation or scale recovery.
- Testing against real Voyager frames.
