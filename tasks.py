"""Invoke entry points for the Voyager pipeline."""

from __future__ import annotations

import logging

from invoke import task

from voyager_flyby import db, pipeline
from voyager_flyby import export as export_module
from voyager_flyby.stages import cog as cog_stage
from voyager_flyby.stages import horizons as horizons_stage
from voyager_flyby.stages import ingest as ingest_stage
from voyager_flyby.stages import normalize as normalize_stage
from voyager_flyby.stages import opus as opus_stage
from voyager_flyby.stages import qc as qc_stage

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")


@task
def ingest(context):
    """Ingest ISS GEOMED labels and image arrays."""
    del context
    ingest_stage.run()


@task(pre=[ingest])
def qc(context):
    """Classify ingested products for downstream use."""
    del context
    qc_stage.run()


@task(pre=[ingest])
def opus(context):
    """Fetch and load OPUS geometry."""
    del context
    opus_stage.run()


@task(pre=[ingest])
def horizons(context):
    """Fetch and load JPL Horizons state vectors."""
    del context
    horizons_stage.run()


@task(pre=[ingest, qc])
def normalize(context):
    """Calculate image percentile thresholds."""
    del context
    normalize_stage.run()


@task(pre=[ingest, qc])
def cog(context):
    """Calculate image center-of-gravity diagnostics."""
    del context
    cog_stage.run()


@task(name="run-all", pre=[opus, horizons, normalize, cog])
def run_all(context):
    """Run all tracked stages serially."""
    del context


@task(name="mark-dirty", positional=["stage"])
def mark_dirty(context, stage, product=None, cascade=False):
    """Mark a stage or product pending, optionally cascading downstream."""
    del context
    connection = db.connect()
    try:
        deleted = pipeline.mark_dirty(
            connection,
            stage,
            product_id=product,
            cascade=cascade,
        )
    finally:
        connection.close()
    for stage_name, count in deleted.items():
        print(f"{stage_name}: removed {count} completion row(s)")


@task
def status(context):
    """Show per-stage done and pending counts."""
    del context
    connection = db.connect()
    try:
        stage_status = pipeline.status(connection)
    finally:
        connection.close()
    print(f"{'stage':<12} {'done':>10} {'pending':>10}")
    for stage_name, done, pending in stage_status:
        print(f"{stage_name:<12} {done:>10} {pending:>10}")


@task(name="export", pre=[normalize])
def export_task(context, name="basic", annotate=False):
    """Render and compile a named export recipe."""
    del context
    destination = export_module.run(name=name, annotate=annotate)
    print(destination)


def _launch_notebook(context, stage_name):
    context.run(
        f"uv run marimo edit src/analysis/notebook_{stage_name}.py",
        pty=True,
    )


@task(name="notebook-ingest", pre=[ingest])
def notebook_ingest(context):
    """Launch ingest diagnostics."""
    _launch_notebook(context, "ingest")


@task(name="notebook-qc", pre=[qc])
def notebook_qc(context):
    """Launch QC diagnostics."""
    _launch_notebook(context, "qc")


@task(name="notebook-opus", pre=[opus])
def notebook_opus(context):
    """Launch OPUS diagnostics."""
    _launch_notebook(context, "opus")


@task(name="notebook-horizons", pre=[horizons])
def notebook_horizons(context):
    """Launch Horizons diagnostics."""
    _launch_notebook(context, "horizons")


@task(name="notebook-normalize", pre=[normalize])
def notebook_normalize(context):
    """Launch normalization diagnostics."""
    _launch_notebook(context, "normalize")


@task(name="notebook-cog", pre=[cog])
def notebook_cog(context):
    """Launch center-of-gravity diagnostics."""
    _launch_notebook(context, "cog")
