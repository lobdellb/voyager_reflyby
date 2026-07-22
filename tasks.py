"""Invoke entry points for the Voyager flyby pipeline."""

from invoke import task

from voyager_flyby import db, pipeline
from voyager_flyby import export as exporter


@task
def ingest(_context):
    """Ingest PDS labels and VICAR image arrays."""
    print(f"ingest: processed {pipeline.run_stage('ingest')} products")


@task(pre=[ingest])
def qc(_context):
    """Apply manual and Saturn-target quality-control flags."""
    print(f"qc: processed {pipeline.run_stage('qc')} products")


@task(pre=[ingest])
def opus(_context):
    """Fetch and load OPUS metadata."""
    print(f"opus: processed {pipeline.run_stage('opus')} products")


@task(pre=[ingest])
def horizons(_context):
    """Fetch and load JPL Horizons state vectors."""
    print(f"horizons: processed {pipeline.run_stage('horizons')} stage runs")


@task(pre=[ingest, qc])
def normalize(_context):
    """Compute low-fidelity histogram thresholds."""
    print(f"normalize: processed {pipeline.run_stage('normalize')} products")


@task(pre=[ingest, qc])
def cog(_context):
    """Compute intensity-weighted center-of-gravity diagnostics."""
    print(f"cog: processed {pipeline.run_stage('cog')} products")


@task(pre=[ingest, qc, opus, horizons, normalize, cog])
def run_all(_context):
    """Run every tracked stage through CoG in dependency order."""


@task
def mark_dirty(_context, stage, product=None, cascade=False):
    """Remove completion state for a stage and optionally its dependents."""
    with db.connect() as connection:
        removed = pipeline.dirty(
            connection, stage, product_id=product, cascade=bool(cascade)
        )
    print(f"removed {removed} completion rows")


@task(name="status")
def status_task(_context):
    """Show per-stage completed and pending counts."""
    with db.connect() as connection:
        rows = pipeline.status(connection)
    print(f"{'stage':<12} {'done':>8} {'pending':>8}")
    for row in rows:
        print(f"{row['stage']:<12} {row['done']:>8} {row['pending']:>8}")


@task(pre=[normalize])
def export(_context, name="basic", annotate=False):
    """Run a fixed export recipe and compile its video."""
    print(exporter.run(name, annotate=bool(annotate)))


def _notebook(context, stage):
    context.run(f"marimo edit src/analysis/notebook_{stage}.py", pty=True)


@task(pre=[ingest])
def notebook_ingest(context):
    """Launch the ingest diagnostic notebook."""
    _notebook(context, "ingest")


@task(pre=[qc])
def notebook_qc(context):
    """Launch the QC diagnostic notebook."""
    _notebook(context, "qc")


@task(pre=[opus])
def notebook_opus(context):
    """Launch the OPUS diagnostic notebook."""
    _notebook(context, "opus")


@task(pre=[horizons])
def notebook_horizons(context):
    """Launch the Horizons diagnostic notebook."""
    _notebook(context, "horizons")


@task(pre=[normalize])
def notebook_normalize(context):
    """Launch the normalization diagnostic notebook."""
    _notebook(context, "normalize")


@task(pre=[cog])
def notebook_cog(context):
    """Launch the CoG diagnostic notebook."""
    _notebook(context, "cog")
