# Turn 47 results

Built by Claude on 2026-12-17 to `turns/47/brief.md`. Nothing is committed.

## What changed

- **`tune_dwell_static/style.css`:** `.pane img[hidden] { display: none; }`. The
  rule `.pane img { display: block; }` had overridden the `hidden` attribute, so
  the blink's original was always on screen and Space did nothing visible.
- **`tune_dwell_static/index.html`:** the counter (`#count`) and the "show only
  selected" box (`#onlySelected`) at the start of the bar.
- **`tune_dwell_static/app.js`:**
  - `visible(s)` decides what the filter shows.
  - `fillMenu` builds the menu from it, always keeping the still on screen, and
    writes the count. `loadStill` calls it.
  - `go` steps to the next visible still.
- **Docs:** `SPEC.md` (*Grey dwell still tuning*: the counter and the filter);
  `KNOWN_ISSUES.md` (`KI-80`: the bug it predicted, and this turn's browser check).

## Verification

- `scratch/turn47_page_check.py` drove the page in headless Chromium (Playwright's
  cached build, `uv run --with playwright`), against the real database and temp
  copies of both input files with three stills selected. Every check passed, with
  no page errors:
  - On load the count reads `image 1 / 38`, the menu has 38 entries, and the
    right pane shows the tuned picture only. Space swaps it for the original and
    back.
  - With all stills shown, → goes to `image 2 / 38`.
  - Ticking the filter on an unselected still gives `image – / 3`, with the 3
    selected stills plus the one on screen in the menu. → goes to the first
    selected (`1 / 3`), → and ← step between them, and ← stops at the first.
  - Deselecting and saving while filtered gives `– / 2`, and the still stays on
    screen and in the menu. → goes to the next selected still (`1 / 2`).
  - Unticking restores all 38 and the still's own position (`11 / 38`).
  - With nothing selected the box will not tick, and the status says why.
- `node --check app.js` passes. The Python suite is untouched by this turn.

The check is not part of `inv test` (`KI-80`).
