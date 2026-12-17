# Turn 48 brief — the dwell section: 4 s each, in time order

Written by Claude on 2026-12-17 from Bryce's request in chat, after he tuned and
selected 15 grey stills in `inv tune-dwell` (committed in `4f6b339`). Too small
to need a plan.

## What changes

1. **Every still is held 4 s,** colour and grey alike. Before this turn grey
   stills took the 3 s default and the three colour stills an explicit 10 s.
2. **The section plays in chronological order, colour or not.**

Bryce does not mind that the section now opens with `C3483201`, from 1980-11-09,
three days before the cut (`KI-19`), but reserves the right to change his mind.

## How (Claude's choice, for Bryce to overrule)

- Make 4 s the **default** (`config.DWELL_HOLD_SECONDS = 4.0`) and drop the colour
  entries' `hold_seconds`, rather than writing `hold_seconds: 4` on every entry.
  The tool adds new grey stills as plain entries, so they get 4 s too. No stage
  reads the key, so nothing is dirtied.
- The order needs no change. The play list was already chronological with colour
  and grey interleaved, however a colour still is dated (first, reference or last
  frame), and `inv tune-dwell` inserts new stills in capture order. The exports
  still play the file's order (turn 45); nothing sorts it at render time.
