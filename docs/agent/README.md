# Agent Documentation

This directory is intended to hold tooling, scripts, and workflows (e.g. `walkthrough.md`, `task.md`) utilized by AI assistants contributing to the Voyager Flyby toolkit.

When working on this codebase:
- Always utilize `uv run` to run the active CLI or testing tools.
- `invoke` replaces Makefiles. Use `uv run invoke --list` to see available commands.
- Caching for heavy files should go directly in `data/cache/images`.
- Relational metadata linking images to points of interest (e.g., Saturn's center) should go into the SQLite database managed by `src/voyager_flyby/cache.py`.
