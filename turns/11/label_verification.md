# Verifying the hand labels — process, for posterity

Records how `turns/11/image_quality_classifications.md` (hand-written) became
`data/inputs/image_quality_labels.json` (structured), and how far the
verification of those labels can actually be trusted. Written because the
verification result is easy to over-read.


## The process

1. **`inv bad-image-triage`** rendered 156 candidate frames — the
   `saturn_bad_images.json` list, the 20 `KI-16` bad-pointing products, and
   `C3492821` — as one six-panel review sheet each, grouped into a directory per
   measured class. See `SPEC.md` → *Bad-image triage*.
2. **A human labelled them by hand** into `image_quality_classifications.md`,
   as prose: a good/bad split, sections per triage class, and either a per-line
   note or one blanket note covering a whole section.
3. **The prose was parsed positionally** — everything before the `## Good images`
   heading is a bad verdict, everything after is good; a section's prose note is
   inherited by every product beneath it until the next heading. Recorded per
   product as `note_scope: line | section | none` so an inherited note is never
   mistaken for a specific one.
4. **Coverage was checked** against the rendered set: 155 of 156 labelled.
5. **Seven batches of 20 sheets went to `claude-haiku-4-5` subagents in
   parallel**, each asked to view every image and judge whether the human's note
   matched what was visible. The eighth batch was interrupted and was done
   directly instead, along with the one unlabelled frame.
6. **Everything was merged** into `data/inputs/image_quality_labels.json`, one
   record per product: triage class, human verdict, human note, note scope,
   dwell flag, capture metadata, and the review.


## How much the verification is worth

**The AGREE/DISAGREE column is worthless.** The subagents returned 140 AGREE, 0
DISAGREE, 0 UNSURE. A verification pass that never disagrees has not verified
anything; it has restated the prompt. Do not read that column as confirmation.

**The free-text descriptions are worth something**, because they were written
per image and can be compared to the human note without going through the
model's own verdict. Sorting both into three content buckets — *nothing* /
*partial* / *substantial* — gives:

| human ↓ model → | nothing | partial | substantial |
|---|---|---|---|
| nothing | 20 | 24 | 0 |
| partial | 2 | 36 | 3 |
| substantial | 0 | 0 | 57 |

75% land on the diagonal, and the shape of the off-diagonal is the informative
part:

- **All 24 of the "nothing → partial" cells come from blanket section notes**,
  none from a per-line note. The blanket note in question reads *"All of these
  have a sliver of rings and nothing else, or nothing"* — it covers both buckets
  by construction, so forcing it into one is a defect of the comparison, not a
  disagreement.
- **Zero per-line "nothing" notes had the model see something.** This is the
  result that carries weight: every time a specific frame was called empty by
  hand, an independent reading of the sheet agreed.
- The three "partial → substantial" cells are wording, not substance
  (`C3483209` "dramatic sliver of rings" vs "dramatic close edge-on view").

**Conclusion:** the labels hold up, but on the strength of the descriptions, not
the verdicts. If this is repeated, ask the reviewing model to describe first and
never to see the human's note until after — the note in the prompt is almost
certainly what produced the unanimous agreement.


## What was found beyond the labels

- **`C3503923_GEOMED` was never labelled** — the only gap in 156. It is heavy
  vertical bar corruption with no recognizable Saturn, matching the
  `C3503623` / `C3503753` / `C3503823` / `C3503853` group the human called bad.
  Recorded with `verdict: null`, then **confirmed bad** on review.
- **`C3487158_GEOMED` appears twice** in the notes, both times good. The second
  entry carries the dwell-section note, so that is the one kept.
- **`C3483213_GEOMED`** was called "just a sliver of ring" and marked bad, but the
  flat-fielded and equalized panels show broad sweeping ring arcs. Flagged
  `disagree_mild`, and on review **promoted to good and flagged for the dwell
  section** — the one verdict this cross-check actually changed.
- **`C3481401_GEOMED`** was called "sliver of ring"; it is a bright arc of
  Saturn's *limb*, not the rings. Re-examined and **left bad**.
- **`C3363955_GEOMED`** is complete and clean below a black dropped-scan band
  across the upper third — a good frame with a real, separable defect, which is
  a useful specimen for future-work item 3. It was already labelled good; the
  band is now recorded in its note.
- **The regular grid of dots is reseau *removal residue*, not reseau marks** —
  see `KI-18`. The archive's `DOCUMENT/PROCESSING.TXT` shows the marks are
  replaced by an average of neighbouring pixels before GEOMED; what survives is
  the interpolated patch. Measured at ~100 px pitch and 2–5% of local signal,
  surviving a median stack of seven frames from different times and filters. A
  bright featureless disc is what makes it visible, which is why the earlier
  attempt to find it in a median stack of empty sky failed.


## Where the labels went

`data/inputs/image_quality_labels.json`. After the first pass: 156 products,
**86 bad, 70 good, none unlabelled**, and **19 flagged as dwell-section
candidates**:

`C3473306` `C3476419` `C3481417` `C3481433` `C3483201` `C3483213` `C3484958`
`C3487158` `C3487625` `C3487639` `C3487903` `C3487917` `C3492654` `C3492658`
`C3492707` `C3503723` `C3503847` `C3503953` `C3504023`

Four records were amended after the first pass; each carries an `amended` field,
and `image_quality_classifications.md` stays the frozen original.

**Two later passes** grew the file to its current **245 products, 159 good, 86
bad, 109 dwell candidates**: `inv excluded` re-examined all 86 rejections and
confirmed every one (they carry `rejection_confirmed`), and
`inv dwell-window-review` reviewed the 93 frames inside the dwell window and kept
all 93, every one becoming a dwell candidate.

**Nothing consumes this file yet.** `qc` still reads `saturn_bad_images.json`,
which is unchanged. Concretely, a re-run today would exclude **49 frames labelled
good — including all 19 dwell candidates** — and would include the 20 `KI-16`
pointing frames, which are labelled good and render blank anyway. Reconciling the two is the work `KI-17` describes, and it
should happen with the dwell-section build (item 1), because three of the labels
only make sense once a dwell section exists to put them in.

Note that the two disagree about `C3492654`, `C3492658` and `C3492707`: they were
moved into `saturn_bad_images.json` earlier this turn as retired passthrough
entries, and the hand review then called all three **good, and dwell
candidates**. The hand review wins; they should come back out of the bad list
when the two are reconciled.
