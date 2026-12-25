# Branches and tags

What each branch and tag in this repository is, worked out on 2026-12-25 from the
git history: commit messages, dates, and what each commit changed. It fills in
the gaps in `branches.md`, the earlier note on `main`. Where the history does not
say something, this file says so rather than guess.

The remote `origin` is `ssh://timothy/home/lobdellb/repos/voyager_flyby4`. It
could not be reached when this was written, so "on origin" below means "had a
remote-tracking branch at the last fetch". Which tags origin already has is not
known; `git ls-remote --tags origin` will tell you.

## The story in order

```
2026-03-29  build1 begins ("Initial buildout by gemini")
2026-05-31  tag version_1_hough_centering
2026-06-12  tag before_analysis_by_synthesis
2026-07-05  main forks off build1 here (1ce6fde)
2026-07-05  tag before_restart_20260706 = branch builds_initial_state
2026-07-06  branch build1 ends: the experiments are deleted and written up
2026-07-09  tag extracted-spec-complete: build2's spec; build2_claude carries on
2026-07-11  tag build2_spec_complete: the spec without Claude's plan
2026-07-22  build2_codex and build2_gemini finish
2026-07-27  tag build2_spec_complete_updated1: two spec fixes
2026-08-01  build2_grok finishes
2026-08-04  build2_codex56_parallel_subtasks and _serial_subtasks finish
2026-08-16  build2_codex_1, _2 and _3 finish
2026-09-14  branch build2_claude_dumb_limb_idea (turn 22's limb fit)
2026-09-22  branch blah (turn 27)
2026-11-21  tag working-color-composites (end of turn 41)
2026-12-22  build2_claude merges main
2026-12-25  tag retired-code-20261225
```

## Branches

### `build2_claude` — this build (on origin; checked out here)
The current pipeline: the build2 spec built turn by turn with Claude (turns 2–50),
75 commits from `extracted-spec-complete` to 2026-12-22. On 2026-12-22 it merged
`main` ("Pulling main onto this branch"). The only file that merge added is
`branches.md`.

### `main` (on origin; the local copy is one commit behind)
**Build1's code as of 2026-07-05**, plus two commits of its own:
- `1ce6fde` (2026-07-05), "Saving state before we fix another batch of bugs": the
  last build1 commit `main` shares. It has all of build1's experiments in working
  code: Hough and CoG centring, the temporal stabilisation methods, stacked fusion
  and analysis by synthesis. It does not have the turn 1 refactor that came the
  same day.
- `60a71c7` (2026-07-23), "Saving branches.md": the branch note.
- `4117713` (2026-08-13), "Cleaning up before goign to github": deletes three
  output logs and edits `parse_opus.py`, `ingest_bad_image_list.py` and
  `synthesis_walkthrough.md`. Only `origin/main` has this one;
  `git pull` on `main` brings it in.

So `main` is not the current pipeline. It is an old build1 snapshot. That includes
the clutter at its root: `test_db*.py`, `tmp_run*.py` and similar.

### `build1` (on origin only)
The first build, 2026-03-29 to 2026-07-06, 58 commits: Hough-circle centring, then
CoG centring, temporal stabilisation, stacked fusion, then analysis by synthesis.

**Its tip is not the working build1.** Its last two commits are the restart:
- `7cfe153` (2026-07-06), "Deleting everything so I can recreate it": deletes the
  experiments (synthesis, temporal registration, the diagnostic dashboards, about
  8,200 lines) and writes four of them up as `retired/*.md`;
- `1b24c84`, "Saving database deletes": adds `turns/1/database_heritage.md`.

That trimmed state is what build2 started from. For build1 with its experiments
still in working code, check out `before_restart_20260706` (after the turn 1
refactor) or `main`'s `1ce6fde` (before it).

### `builds_initial_state` (on origin only)
The same commit as tag `before_restart_20260706` (`4474287`, 2026-07-05): build1
just before the restart, with nothing of its own. It duplicates the tag, and
either one alone would do.

### `build2_claude_dumb_limb_idea` (local only, never pushed)
One commit, `df03aaf` (2026-09-14): turn 22's limb-fit stage, which estimates
Saturn's centre from edge points near the SPICE-predicted limb. It branches off
`build2_claude` at `c2ad3f6` (2026-09-12). It was rejected and never merged;
`HISTORY.md` (*Limb fitting*) says why. It exists only on this machine, so push
it if you want to keep it.

### `blah` (local only)
Points at `15d5322` (2026-09-22, turn 27): "Made a family of images so I could see
that teh render is working". That commit is on `build2_claude`'s own line, so this
branch holds nothing `build2_claude` lacks. `git branch -d blah` deletes it
safely; git refuses to if that is ever not true.

### The other agents' builds (all on origin only)
Each started from one of the spec tags below and is one to three commits: the
agent's plan and its build of turn 2. None was developed further. The model names
come from `branches.md` and from the branch names; the commits themselves do not
record which model ran.

| Branch | Starts from | Finished | Lines added | Notes |
|---|---|---|---|---|
| `build2_codex` | `build2_spec_complete` | 2026-07-22 | ~5,000 | Codex 5.6 (`branches.md`) |
| `build2_gemini` | `extracted-spec-complete` | 2026-07-22 | ~5,000 | Gemini 3.5 Flash (`branches.md`). It strips Claude's plan in its own commit, then writes its plan (07-18) |
| `build2_grok` | `build2_spec_complete_updated1` | 2026-08-01 | ~5,400 | Grok |
| `build2_codex56_parallel_subtasks` | `build2_spec_complete_updated1` | 2026-08-04 | ~13,800 | Codex 5.6, split into narrow tasks, each a fresh agent (`turns/2/execution_plan.md`) |
| `build2_codex56_serial_subtasks` | `build2_spec_complete_updated1` | 2026-08-04 | ~12,700 | Same idea. The name says serial, but its plan also lets agents in one "wave" run at once, so the files don't make the difference clear |
| `build2_codex_1`, `_2`, `_3` | `build2_spec_complete_updated1` | 2026-08-16 | ~4,900–5,800 | Three builds of the same spec on the same day, all "Saving finished state." They look like repeat runs; nothing records the model or setup |

## Tags

All tags are lightweight except `retired-code-20261225`, which is annotated.

| Tag | Commit | Date | What it marks |
|---|---|---|---|
| `version_1_hough_centering` | `26632e0` | 2026-05-31 | Build1's first centring approach: Hough circles plus a radius-versus-date model (April–May). The next commit, `f73efda`, is "Stripping all the non-great centering work and starting over", followed by CoG centring, which "worked startlingly well". |
| `before_analysis_by_synthesis` | `38ecd4b` | 2026-06-12 | Build1 after CoG centring, five temporal stabilisation methods and stacked fusion (v2 "didn't really work better"), and before analysis by synthesis began (`c669065`, 2026-06-14). |
| `before_restart_20260706` | `4474287` | 2026-07-05 | Build1 at its fullest: everything above plus analysis by synthesis, the post-facto `turns/starting_state/build.md`, and turn 1's refactor into a DAG-like pipeline. The next commit deletes the experiments. Same commit as branch `builds_initial_state`. |
| `extracted-spec-complete` | `667e485` | 2026-07-09 | The build2 spec (`turns/2/build.md`) and Claude's turn 2 plan, finished. `build2_claude` continues from here and `build2_gemini` starts here. |
| `build2_spec_complete` | `26ee700` | 2026-07-11 | The same spec with Claude's turn 2 plan deleted ("Removing claude plan from the codex branch"), so another agent writes its own. `build2_codex` starts here. |
| `build2_spec_complete_updated1` | `a661b48` | 2026-07-27 | The spec fixed for "the UNK issue and the wrong sized file issue" (`turns/2/build.md`, +94/−29). The `source_files` link now points to `../../voyager_flyby4/source_files`. The later agent builds start here. |
| `working-color-composites` | `c89e19a` | 2026-11-21 | End of turn 41, when the off-pipeline colour composites first worked; turn 42's reorganisation starts with the next commit. **The colour code is not in this commit**: it lived in gitignored `scratch/`. Turn 42 moved it into `retired/turn42/scratch/flicker/color/`, which is in `retired-code-20261225`. |
| `retired-code-20261225` | `67b7d3b` | 2026-12-25 | The last commit holding `retired/` and the code removed on 2026-12-25: the `register` chain functions, the turn-35 override migration and format-1 import. `HISTORY.md` cites paths in it. |

## Pushing

- `git push origin retired-code-20261225` pushes just the new tag.
  `git push --tags` pushes every tag, which is harmless for any origin already has.
- `git push --follow-tags` pushes only annotated tags, which here means only
  `retired-code-20261225`, and only together with a branch push.
- To keep the limb-fit branch: `git push origin build2_claude_dumb_limb_idea`.
