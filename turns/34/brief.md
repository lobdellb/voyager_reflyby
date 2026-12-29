# Turn 34 — inventory of the centring/registration code, and a backup of the hand corrections

*Written by Claude, retroactively, from the conversation of 2026-10-25. This
turn was a survey plus a side trip; the refactor it set up is `turns/35`.*

## 1. What was asked

The user could no longer say which of the centring mechanisms (SPICE schedule,
`register` chain, `register_jump`, `register_override`, export recipes) depend on
which, or how they are stitched into the film. Ask: an inventory of all of it.

## 2. What was produced

- `turns/34/inventory.md` — layers, entry points, call graph, tables, join
  points, and eight design seams. Frozen survey as of commit `b7868c9`.
- **Side trip: a checked-in backup of the hand corrections.**
  `data/inputs/register_overrides.json` (109 rows), `inv export-overrides` /
  `inv import-overrides` (`annotate.export_overrides` / `import_overrides`),
  round-trip test in `tests/test_annotate.py`. Closes the substance of `KI-44`
  (now "Mitigated"; the export is a manual step).
- A finding made while preparing turn 35: `register` was computed at a different
  zoom than the current schedule for 57% of frames — `KI-45`.

## 3. What moved to turn 35

The design discussion (offset convention, single composer, neighbour access, dead
ends), its settled decisions, and the open questions that used to be listed here.
