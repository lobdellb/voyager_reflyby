# Turn 46 — a tuning tool for the grey dwell stills

Delta after the Nov 24 contrast trial (`scratch/single_filter_enhance.py`, grids in
`output/single_filter_enhance_20261124/`) and Bryce's review of it on 2026-12-09.
Drafted by Claude on 2026-12-09 at Bryce's request; his answers are under Decisions.

1. **A new browser tool, `inv tune-dwell`, for tuning the grey dwell stills one at a
   time.** It is built like `inv annotate-jumps`: a Flask app on 127.0.0.1 whose
   server does all the pixel work. The browser only shows the PNGs and draws the
   histograms from counts the server sends, so there is one rendering path and no
   JavaScript copy of the maths. It is a separate app, not a mode of the jump tool.

2. **Its menu is Bryce's 38 picks.** Today they exist only as the `GIVEN` list in
   gitignored scratch. They move into the tuning file (item 5), in time order:

   ```
   C3483201 C3487158 C3487639 C3487903 C3487917
   C3492654 C3492658 C3492707 C3492714 C3492728 C3492734 C3492746 C3492756
   C3492803 C3492817 C3492821 C3492832 C3492836 C3492840 C3492844
   C3493316 C3493320 C3493334 C3493638 C3493644 C3493654 C3493701
   C3493827 C3493845 C3493910 C3494048 C3494100 C3494104 C3494116
   C3494401 C3495626 C3497504 C3497511
   ```

   - Two are guesses, since the IDs as given are not in the archive. Bryce keeps
     them: `C3493910` (given as C3493940) and `C3495626` (given as C3495926).
   - The first five were captured on 11-09 and 11-10, before the dwell window.
     They stay on the menu; selecting one makes `KI-19` live.
   - All 38 are flagged `dwell_candidate`, so the play list's checks accept any of
     them.

3. **A still's look is a black point, a white point and one global curve.** Every
   pixel goes through the same curve, so brightness order holds across the whole
   frame. There are no local edits (high-pass, tone mapping, tiled CLAHE) and no
   reseau refill: the archive's own reseau repair is kept as it is. Global is more
   faithful, more convincing and simpler. The trial's reseau fill also turned each
   mark into a ~23 px grainless blob, far more visible than the archive's own
   smudge.
   - **Black and white are in DN.** They start at the main film's 1%/99%
     (`stretch.percentile_thresholds`). That is right on the 31 picks Saturn fills.
     On the seven with sky (01, 06, 08, 15, 16, 37, 38 in time order) the 99% point
     clips 2–7.5% of Saturn, and on `C3487639` it lands on saturation. Fixing those
     by hand is the tool's job.
   - **The curve** maps x = (DN − black) / (white − black), clipped to 0–1, to an
     output of 0–1. There are five choices. `curve_shapes.png` (in this folder)
     draws the last four and where each puts its contrast:
     - **linear**: no parameters;
     - **power**: y = x^g;
     - **S-curve**: a logistic with a centre and a strength, rescaled to run from
       (0, 0) to (1, 1);
     - **contrast bump**: the slope is 1 + amount × a Gaussian with a centre and a
       width, integrated and rescaled. The centre says where in the range the
       contrast goes;
     - **histogram blend**: the slope is (1 − amount) + amount × the frame's
       histogram, counted over the pixels between the black and white points. An
       amount of 0 is linear and 1 is full equalisation.

     Each curve's neutral setting is linear, so switching curves starts from the
     untouched image. Log was considered and dropped: it has the power curve's
     shape with no knob.
   - **Missing data (at or below −40 DN) and saturated pixels (32767)** are left out
     of every histogram and of the blend's counting. They draw black and white,
     as now.

4. **The screen.**
   - **Left:** the still at linear 1%/99%, fixed, for reference. **Right:** the
     tuned still. An untuned still starts identical to the left one. They are shown
     side by side, scaled to fit, with a key to blink between them in one place and
     a 1:1 zoom. Hovering shows the DN under the pointer.
   - **Before histogram** (in DN): the black and white points marked, and the curve
     drawn between them. Its axis runs wider than 1%–99% so the points can move
     outward. A toggle switches the counts to a log scale. **After histogram:**
     0–255.
   - **Black and white move in steps from the keyboard:** A/Z move black up/down,
     S/X move white up/down. One press moves the point by one output grey level,
     (white − black) / 255 DN, rounded to a whole DN and at least 1 DN. Shift moves
     10 grey levels. A typed value and a reset to 1%/99% are also available. The
     points are always whole DN, like the data. The pickles store whole-number DN as
     float32; every tone calculation is done in floats, and only the output image is
     rounded to 8 bits.
   - A curve selector, and the chosen curve's parameters as sliders that show their
     values.
   - The still's time, camera, filter and exposure; next/previous keys; and a list
     of the 38 showing which are tuned and which are selected.
   - Nothing reaches disk until Save. An indicator shows unsaved changes.

5. **Settings live in `data/inputs/dwell_grey_tuning.json`, checked in.** It holds
   the 38-frame menu and, per product ID, the black and white points, the curve
   and its parameters. A still with none is untuned: linear 1%/99%. The settings
   do not go in the cache database, which is where `KI-44`'s hand corrections sat
   with no backup.

6. **Selecting a still means listing it in the play list.** Save adds
   `{"product_id": "..."}` to `data/inputs/dwell_sequence.json` for a newly
   selected still, at its chronological place (a colour entry is dated by its
   reference channel). For a deselected still, Save removes its entry. Every other
   entry is left alone: colour stills, order, holds and notes. The tool re-reads
   the file before writing, so hand edits survive. The tuning file does not
   record selection, so the two files cannot disagree: the tool shows a still as
   selected exactly when the play list lists it. Hold times and order remain hand
   edits.

7. **The films draw a grey still from its tuning.** Both exports render a grey
   entry through the same code the tool uses, reading the still's settings from
   the tuning file at render time. Re-tuning a selected still therefore needs no
   play-list change.
   - **A grey entry no longer takes a `stretch`.** Loading refuses one, as it
     already does on colour entries. No grey entry exists today, so nothing breaks.
     `zoom` stays.
   - **The default for a still with no settings** changes from `equalized` to
     linear 1%/99%.
   - **The grey film's stand-in for a colour still (`KI-78`)** draws its reference
     channel the same way: its tuning if it has any, otherwise linear 1%/99%.
   - **The five named stretches stay for the review sheets** (`inv dwell-options`
     and the triage), but they are no longer a play-list choice.
   - **A still's settings become part of its PNG's name,** as everything else that
     decides its pixels already is. A resumed run then never reuses a still made
     with old settings.
   - **The play-list check also covers each grey still's settings** (a known curve,
     parameters in range, black below white) before rendering starts.

**Deliverable:** the tool, running under `inv tune-dwell`, and a check that a tuned
still in the colour film is pixel-identical to the tool's right-hand image before
the film resizes and captions it.

**Out of scope:**
- Local contrast methods and reseau refill (item 3).
- A second pair of set points saying which part of the histogram the blend
  counts. Add it later if a frame needs it.
- Dragging the black and white markers with the mouse: keys and a typed value
  instead.
- Zoom, framing and hold times in the tool. These stay hand edits in the play
  list.
- Tuning colour stills, or frames beyond the 38.

## Decisions (Bryce, 2026-12-09)

- Global curves only. The black and white points start at 1%/99%: the trial's
  subject-based black and white points did not add enough to justify their
  complexity.
- Log is dropped. Linear is its own choice.
- No reseau re-fix, for the grey stills.
- The left image is the fixed linear 1%/99% version, and the right image starts
  the same way.
- The histogram blend counts the pixels between the black and white points. There
  is no second pair of set points for now.
- The two guessed IDs stay.
- Black and white move in keyboard steps of one output grey level (item 4). On the
  narrowest frame, `C3494104` (27 DN between 1% and 99%), the 1 DN minimum step is
  about 9 grey levels.
- Grey entries lose `stretch` and always draw from their tuning (item 7), since the
  field becomes redundant.
- The tuning file holds how each still looks. The play list alone holds whether it
  plays, and the tool edits it only on Save (items 5–6).
