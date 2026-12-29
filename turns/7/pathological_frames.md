# Turn 7 — pathological frame review

Record of a hand review prompted by a grey-mush frame spotted in the turn-7
video (`image_04692.png`).

## How they were found

`histogram_norm.p99` is a clean discriminator. A healthy frame has `p99` in the
hundreds to thousands because Saturn is bright in it; when `p99` collapses to
single digits, the brightest thing in the frame *is the background*.

| `p99` threshold | frames in the export |
|---|---|
| < 20 | 8 |
| < 50 | **16** |
| < 100 | 19 |
| < 200 | 89 |

Median `p99` across the export is 904. The 16 frames below 50 were extracted
from the PDS archives in **RAW**, **CALIB** and **GEOMED** form and compared side
by side with histograms — see `output/pathologicals/`.

## What they turned out to be

**Twelve are genuinely broken** and were added to `saturn_bad_images.json`
(119 → 131 entries):

`C3276201`, `C3359339`, `C3359341`, `C3359343`, `C3359345`, `C3462545`,
`C3471727`, `C3494214`, `C3496417`, `C3496445`, `C3512023`, `C3519759`

**Four are kept:**

| product | verdict |
|---|---|
| `C3494104` | **valid** — wide angle looking down at the rings near closest approach. Needs special normalization handling: see `KI-12` |
| `C3520520` | fine |
| `C3520527` | fine |
| `C3530003` | good |

## Why they had never been noticed

Two independent reasons, both worth remembering.

**They look black in RAW.** The pathology only appears *after* calibration. For
`C3462545` the RAW frame is black apart from a band of readout stripes and the
reseau dot grid — during a hand review it reads as an empty frame, not a broken
one. The PDS calibration step then amplifies the empty frame's dark-current
structure into a visible gradient (RAW median 0 → CALIB median −320), which the
percentile normalizer stretches across the full output range.

**Turn 5's scaling made them prominent.** Same frame, same data:

| | mean brightness | share of canvas covered |
|---|---|---|
| turn 4, zoom 1.0 | 31 | 25% |
| turn 7, zoom 4.74 | 116 | **100%** |

Previously a dim grey square in a mostly-black canvas; now magnified to fill the
frame. Nothing about the data changed — the magnification did. See
`output/pathologicals/_why_newly_visible.png`.

## Follow-up

- The `p99` screen should be run over all `is_used` images, not just the export
  set, to find any remaining candidates.
- The normalizer should not amplify a frame with no bright content into
  full-range mush; hand curation will never catch every one. This belongs in the
  normalization turn alongside `KI-12`.
