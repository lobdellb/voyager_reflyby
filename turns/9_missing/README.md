# turns/9_missing — work that shipped without a turn

This folder is **not a normal turn**. It has no `brief.md` written in advance and
no `plan.md`, because the work it describes was done directly, between sealing
turn 8 and today, without either. `retrospective.md` reconstructs it after the
fact so the record is not simply missing.

Everything here was recovered from the commits, the code as it now stands, and
measurements taken against the live cache DB and the rendered output. Statements
of *intent* are inferences from commit messages and code comments and are marked
as such — the operator should correct them where they are wrong.

## What is accounted for where

| Commit | Date | Where it is documented |
|---|---|---|
| `02858db` | 2026-08-19 | Turn 7 (`turns/7/`) |
| `f56b533` | 2026-08-19 | `turns/7/pathological_frames.md` + `KI-12` — bad list 119 → 131 |
| `a2e7182` | 2026-08-22 | Turn 8 (`turns/8/`) — "Saving state" is the turn-8 build |
| `4335d30` | 2026-08-22 | **Here** — passthrough, cut-2 move, per-filter export |
| `476310c` | 2026-08-22 | **Here** — the passthrough list itself; also `turns/8/rare_filters.md` |

So the genuine gap is the last two commits: three changes to behaviour that
`SPEC.md` did not describe until now.

## What it cost

`SPEC.md` described a `saturn_stabilized` recipe that stood Saturn's pole
upright — the turn-7 behaviour, replaced by turn 8's constant tilt — and knew
nothing about passthrough frames, the `--filter` flag, or the moved camera cut.
Its measured figures still described a 9,802-frame export that no longer exists.
A reader rebuilding from the spec would have built the wrong system.

Both files are now current: `SPEC.md` describes what the code does, and the two
compromises this work introduced are catalogued as `KI-13` and `KI-14`.
