# Turn 45 — colour stills in the dwell section, played in file order

Delta after turn 44's review output. Bryce looked through the 11 colour stills
from `inv dwell-runs` and chose three. Drafted by Claude on 2026-12-08 at Bryce's
request; the open questions are at the end.

1. **The film's dwell section can show a colour still.** A dwell entry can now
   name a colour set: the frames a colour still is built from. The film composes
   it from those frames with `inv dwell-runs`' pixel work (`dwell_runs.compose_still`:
   aim shift, ECC alignment, reseau refill, `colour.to_rgb` at `COLOUR_SATURATION`)
   at render time. It does not read a PNG from `output/`: `output/color_picked/` only
   records which stills Bryce chose.
2. **Throw out the current selection and play these three instead.** The five
   enabled stills are a seeded-random placeholder (`KI-20`). The new sequence is:

   | Picked file | Frames |
   |---|---|
   | `run_09_1980-11-12_colour_1_1122-1129_VGO` | `C3492832` VIOLET, `C3492836` GREEN, `C3492840` ORANGE (11-12 11:22–11:29) |
   | `run_11_1980-11-12_colour_1_1802-1807_VG` | `C3493654` VIOLET, `C3493701` GREEN (11-12 18:02–18:07) |
   | `run_22_1980-11-14_colour_1_0011-0022_BVO` | `C3497436` BLUE, `C3497443` VIOLET, `C3497450` ORANGE (11-14 00:11–00:22) |

   They play in capture order, each held for 10 s, so the dwell section is
   30 s.
3. **The stills play in the order the file lists them.** Bryce wants to arrange
   the section by editing the file once the grey stills are chosen too. This
   reverses turn 11's rule that the section always plays in capture order.
4. **The sequence file lists only what plays.** Today
   `data/inputs/dwell_sequence.json` lists all 109 dwell candidates, 5 enabled
   and 104 `enabled: false`, so it is both a menu of everything playable and the
   play list. It becomes only the play list, one entry per still in play order;
   the 104 disabled entries are dropped. Nothing else is: the labels file still
   flags all 109 `dwell_candidate`s, and `inv dwell-runs` / `inv dwell-options`
   still render them for browsing. The old file stays in git history, along with
   its per-frame stretch choices and notes.
   Proposed shape, one entry per line so reordering means moving lines:

   ```json
   {
     "description": "...",
     "sequence": [
       {"colour": ["C3492832_GEOMED", "C3492836_GEOMED", "C3492840_GEOMED"], "note": "run 09, VGO"},
       {"colour": ["C3493654_GEOMED", "C3493701_GEOMED"], "note": "run 11, VG"},
       {"colour": ["C3497436_GEOMED", "C3497443_GEOMED", "C3497450_GEOMED"], "note": "run 22, BVO"}
     ]
   }
   ```

   A grey still stays as it is now: `{"product_id": "...", "stretch": "flat"}`.
   `hold_seconds`, `note` and `enabled` remain optional on either kind.
   `enabled: false` benches an entry without deleting it.
5. **A colour still is checked before rendering starts, like a grey one.**
   - Every frame must be a `dwell_candidate`.
   - Colour filters may not repeat.
   - The set needs GREEN or ORANGE plus BLUE or VIOLET.
   - If a set does not compose (channels refused, too little overlap), the
     export stops with the reason instead of quietly dropping the still.
6. **Caption and framing match a grey still's.** The caption is "dwell still" with
   the reference channel's time, speed and distance. The framing is
   source-centred and unrotated at the default scale, the framing `dwell-runs`
   already uses.

**Settles `KI-19`, `KI-20`, `KI-77` as follows:**
- `KI-19`: these three stills were all captured inside the dwell window
  (1980-11-12 09:55 → 1980-11-15 08:19), so there is no time jump at either cut.
  The entry is reworded because the section is no longer sorted by time.
- `KI-20` closes: the selection is now a hand pick.
- `KI-77`: Bryce chose these three by eye, so translation-only alignment is
  accepted for them. The entry stays open for the sets that make no still.

**Out of scope:**
- Contrast enhancement of the grey stills, and choosing them. That is a later
  step: hand-tuning a hand-picked set of grey frames before any of them go into
  the play list. Where its per-still settings live is that turn's design. This
  turn only keeps a grey entry able to name a frame and how it is drawn.
- A per-entry `zoom` for colour stills.
- Changing how `inv dwell-runs` groups sets.

**Deliverable:** a low-resolution preview of the colour film with the new dwell
section, plus a check that each still in the film shows the same picture as its
`dwell-runs` PNG apart from the caption.

## Decisions (Bryce, 2026-12-08)

- **The grey film (`inv export`) shows a stand-in.** It reads the same file, and
  has no colour work. For a colour entry it shows the set's reference channel
  (GREEN, else ORANGE) in grey with the default stretch (`equalized`). The two
  films keep the same dwell section: same stills, same order, same length. Bryce
  doesn't expect to use the grey film; this just keeps it working until the
  planned generic reshape decides whether to retire it.
- **The 104 disabled entries go (item 4).** Grey stills will reach the play list
  through a later hand-tuning step that works on Bryce's own picks, so that
  step's list of picks takes over the menu role. The play list only says what
  plays, and in what order.
- **Order: chronological** (run 09, 11, 22). That is probably how the finished
  section will be ordered too, but the file decides.
- **Hold: 10 s each**, written on each entry so it can be tuned later as a
  finishing touch. The config default (`DWELL_HOLD_SECONDS`, 3 s) is unchanged.
