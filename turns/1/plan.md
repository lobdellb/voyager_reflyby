# Turn 1 Plan: Pipeline Re-architecture & Stage Dependency Management

This plan designs a structured way to manage stage execution in the Voyager Saturn Flyby pipeline, ensuring dependencies are self-verifying and stored inside the SQLite database. It also unifies the export interface and cleans up the architecture diagrams.

## 1. Database Checkpoint Registry
A new table `pipeline_checkpoints` will track completed stages:
- `stage_name` (TEXT PRIMARY KEY)
- `completed_at` (TEXT)
- `parameters` (JSON)
- `status` (TEXT)

## 2. Pipeline Stage DAG
We will define an explicit pipeline dependency graph (DAG) in Python under `src/voyager_flyby/stages.py`.
Each stage will have:
- A unique name.
- A list of predecessor stage names.
- A validator function that checks if the database state is correct for execution.
- An assert wrapper to check that predecessor stages are marked as completed in the database.

## 3. Unified Export & Video Compilation
Consolidate separate export and video generation tasks (`export-spring`, `make-video-cog`, etc.) into a unified set of commands:
- `uv run inv export --source=<cog|spring|synthesis|synthesis3d>`
- `uv run inv make-video --source=<cog|spring|synthesis|synthesis3d>`

## 4. Simplified Documentation & Diagrams
- Reorganize the Mermaid diagrams in `build.md` into distinct control flow and data flow diagrams.
- Write the final updated system state to `turns/1/build_out.md`.

## 5. Verification Plan
- Unit tests in `tests/test_stages.py` verifying validation rules and status updates.
- Verify status output with a new `inv pipeline-status` command.
