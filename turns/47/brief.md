# Turn 47 brief — small fixes to the grey dwell still tuning page

Written by Claude on 2026-12-17 from Bryce's requests in chat, after his first
session with `inv tune-dwell` (turn 46), which he judged good enough to use. Too
small to need a plan.

## What changes

1. **The blink bug.** A third picture showed under the tuned one. It is the
   original, which should stay hidden until Space swaps it into the right pane;
   the stylesheet made it always visible (`KI-80`). Fix it so the page shows two
   pictures and Space blinks.
2. **A counter.** Show `image <n> / <count>` at the top.
3. **"Show only selected."** A tick box that switches the menu and ←/→ between
   all 38 stills and only the selected ones.

## Decided along the way (by Claude, for Bryce to overrule)

- "Selected" means selected **as saved** — what is in `dwell_sequence.json` —
  not the unsaved state of the page's "selected" box.
- With the filter on, the count is over the selected stills. The still on screen
  stays in the menu even when it is not one of them (its count reads `–`), so
  deselecting and saving it does not make it vanish; ←/→ then go to the nearest
  selected still.
- With nothing selected, the box refuses to tick and says why.

No change to the server, the tuning file, the films or the tests.
