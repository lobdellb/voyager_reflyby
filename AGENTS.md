# Instructions for coding agents

This repo turns Voyager 1's raw Saturn imagery into a first-person timelapse
film. `README.md` says what it is and maps the docs; `docs/how-it-works.md`
explains the system.

## The spec

**The manuals in `docs/` are the spec**: a *living* description of how the
system works **now**. Present tense, descriptive, no history and no "this turn".
Together they are the specification usable for a full rebuild, maintained
continuously rather than reconstructed later. The rebuild detail is in
`docs/reference/` (each stage, render and tool) and `docs/code-structure.md`
(the machinery they share); `docs/design.md` says what the system is for.

Each turn is a delta against the spec, recorded in two files:

- **`turns/{N}/brief.md`**: what I want to be different this turn, and why.
  Small: it does not restate the parts of the system that aren't changing. It
  cites `KI-N` ids from `KNOWN_ISSUES.md` when a turn fixes one.
- **`turns/{N}/plan.md`**: the implementation plan for that delta.

Both are frozen once the turn is done; other files in a turn folder (results,
explainers, figures) are records of that turn. Earlier turns used a `build.md`
that was copied forward and grown; `turns/1`, `turns/2` and
`turns/starting_state` are preserved in that older form, and turns 5, 7, 8 and
40–42 also have one. Briefs and plans written before 2026-12-27 say `SPEC.md`:
read that as the spec.

## Workflow

1. I write `turns/{N}/brief.md`.
2. You read it, restate it lightly, and list unresolved questions,
   under-specified behavior, and design problems. Read the parts of the spec the
   brief touches; read the code for anything else you need. Don't read prior
   turns' files unless the brief points you at them. Read `HISTORY.md` before
   proposing an approach to a problem it covers: if an idea is already there, say
   so, and say what is different this time.
3. I edit `brief.md` to answer the questions. We iterate on steps 2–3 as a
   conversation until the specification is clear, sensible, and complete.
4. I ask you to write `turns/{N}/plan.md`, which we may also iterate on.
5. You build.
6. You run tests until everything works, and fix what doesn't.
7. **You update the spec and the records** as part of the build — not as a
   follow-up chore. This applies to turn builds and to any other change that
   alters stages, schemas, config, tasks, or documented behavior; it does not
   apply to trivial edits that change nothing a reader of the spec would care
   about.
   - The spec: describe the new behavior in present tense, in the manual that
     covers it: usually `docs/reference/`, and `docs/operating.md` if how to do
     something changed.
   - `KNOWN_ISSUES.md`: set the status of any issue the turn closed, and **add
     new entries** for compromises made or limitations discovered along the way.
     Record them rather than quietly papering over them — a compromise nobody
     wrote down is indistinguishable from a bug six months later. Ids are never
     reused or renumbered, and closed entries stay in place with their status
     updated.
   - `HISTORY.md`: when an approach is dropped, declined or replaced, add an
     entry — what it was, what was measured or decided, and where its code
     went (a tag or the last commit that had it). Entries are added, not
     rewritten.
   - `FUTURE_WORK.md`: mark items done or dropped; item numbers are never
     reused.

## Rules for agents

- **Never commit.** The user does all committing.
- `uv`, `invoke` and `pre-commit` are installed system-wide. Run everything
  through `uv` when it can be (`uv run pytest`, `uv run inv <task>`).
- Put experiments and throwaway files in `scratch/`.

## Shell traps that have already cost time

- **`pgrep -f "inv export"` matches its own command line**, so a wait loop built
  on it never terminates. Poll a file count, or match on a PID.
- **`tar ... | head -n` kills tar with SIGPIPE** and will silently truncate a
  multi-archive extraction loop after the first archive.
- **Background `nohup` jobs outlive the task that launched them.** A "task
  completed" notification usually means the *launcher* returned, not that the
  work finished. Check the artifact, not the notification.

## Rules for code, checking a change, and keeping the docs

These are in `CONTRIBUTING.md` and apply to agents in full. Claude Code imports
the file here:

@CONTRIBUTING.md
