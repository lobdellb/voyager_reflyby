# Turn 1 Plan: Paring Down the Pipeline

This document captures the plan to pare down the Voyager Saturn Flyby pipeline, removing the centering, spring stabilization, temporal registration, and analysis-by-synthesis stages.

## Steps of the Plan

1. **Extract retired code and create archive files in `retired/`**:
   - `retired/coarse_centering.md` (Hough & Center of Gravity)
   - `retired/temporal_registration.md` (Pairwise Template Tracking)
   - `retired/spring_stabilization.md` (Elastic Anchor Path Smoothing)
   - `retired/analysis_by_synthesis.md` (3D Optimization Renderer & Powell fits)
   
2. **Delete the source code and associated tests/scripts**:
   - `src/voyager_flyby/synthesis.py`
   - `src/voyager_flyby/temporal_registration.py`
   - `src/tools/diagnose_failures.py`
   - `tests/test_synthesis.py`
   - `tests/test_temporal_registration.py`
   - `tests/test_temporal_export.py`
   - `tests/test_diagnose_failures.py`
   - `tests/test_diagnostics.py`
   - Various debug and scratch files (e.g. `test_pc.py`, `debug_loss_landscape.py`, etc.)
   - Various obsolete marimo dashboards from `src/analysis/`

3. **Clean remaining core files**:
   - `src/voyager_flyby/pipeline.py`: Remove all retired steps and simplify `export`.
   - `src/voyager_flyby/cache.py`: Remove all retired query helpers.
   - `src/voyager_flyby/schema.py`: Clean the schema definitions and drop retired tables.
   - `src/voyager_flyby/stages.py`: Register only `ingest`, `flag_bad`, and `fetch_geometry` stages.
   - `src/voyager_flyby/config.py`: Remove retired parameter definitions.
   - `src/voyager_flyby/filters.py`: Remove retired DB query filters.
   - `tasks.py`: Keep only kept pipeline tasks (`ingest`, `flag-bad-images`, `export`, `make-video`, `fetch-geometry`, `pipeline-status`).

4. **Update tests**:
   - Clean `tests/test_pipeline_stages.py` of retired stage tests.
   - Clean `tests/test_cache.py` and `tests/test_schema.py` of retired columns.
   
5. **Verify and Document**:
   - Run unit tests to ensure they all pass.
   - Revise `turns/starting_state/build.md` and write to `turns/1/build_out.md` to capture the new baseline.
