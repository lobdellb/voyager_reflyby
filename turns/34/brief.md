# Turn 34 — inventory and reorganization of the centring / registration code

*Written by Claude from the user's request of 2026-10-25.*

## 1. What prompted this

Centring Saturn has accreted several mechanisms across turns 5–33 (SPICE
schedule, frame-to-frame `register` chain with CoG drag, `register_jump`
ranking, the hand-correction `register_override`, recipes in `export`). The
user can no longer say which depends on which or how they are stitched into
the video, and wants them modular, composable, and stored systematically.

## 2. This turn so far: survey only

`turns/34/inventory.md` — the inventory (layers, entry points, call graph,
tables, join points, seams). No code changed, no SPEC/KNOWN_ISSUES edits
(nothing about behaviour changed).

## 3. Open — for the user to decide after reading the inventory

- Is the goal a **refactor** (single "final geometry" function / table, unit
  cleanup, break the `register` ↔ `export.select_frames` cycle) or a
  **redesign** (e.g. all corrections as one ordered, versioned list of
  correction layers)?
- Should `register_override` become a checked-in artifact (KI-44) as part of this?
- Should L3 corrections feed back into the chain (re-run `register` seeded by
  hand-fixed frames)?
- Retire `attribution` / `attribution-eval` (turn 33)?
