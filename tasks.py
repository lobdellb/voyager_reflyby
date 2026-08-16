"""Invoke interface for the Voyager flyby pipeline."""

from __future__ import annotations

import logging

from invoke import Context, task


def _run_stage(name: str) -> None:
    from voyager_flyby.pipeline import run_stage

    processed = run_stage(name)
    print(f"{name}: processed {processed}")


@task
def ingest(_context: Context) -> None:
    """Ingest ISS GEOMED labels and images."""

    _run_stage("ingest")


@task(pre=[ingest])
def qc(_context: Context) -> None:
    """Apply image quality-control decisions."""

    _run_stage("qc")


@task(pre=[ingest])
def opus(_context: Context) -> None:
    """Fetch and load OPUS geometry."""

    _run_stage("opus")


@task(pre=[ingest])
def horizons(_context: Context) -> None:
    """Fetch and load JPL Horizons state vectors."""

    _run_stage("horizons")


@task(pre=[ingest, qc])
def normalize(_context: Context) -> None:
    """Calculate histogram normalization thresholds."""

    _run_stage("normalize")


@task(pre=[ingest, qc])
def cog(_context: Context) -> None:
    """Calculate center-of-gravity diagnostics."""

    _run_stage("cog")


@task(pre=[opus, horizons, normalize, cog])
def run_all(_context: Context) -> None:
    """Run every tracked stage through CoG."""

    print("run-all: complete")


@task(pre=[normalize])
def export(_context: Context, name: str = "basic", annotate: bool = False) -> None:
    """Render and compile a named export recipe."""

    from voyager_flyby.export import run

    output = run(name=name, annotate=annotate)
    print(output)


@task
def mark_dirty(
    _context: Context,
    stage: str,
    product: str | None = None,
    cascade: bool = False,
) -> None:
    """Remove stage completion state."""

    from voyager_flyby.db import connect
    from voyager_flyby.pipeline import get_stage
    from voyager_flyby.pipeline import mark_dirty as apply_dirty

    get_stage(stage)
    connection = connect()
    try:
        result = apply_dirty(
            connection,
            stage,
            product_id=product,
            cascade=cascade,
        )
    finally:
        connection.close()
    for name, count in result.items():
        print(f"{name}: dirtied {count}")


@task
def status(_context: Context) -> None:
    """Show done and pending counts for each tracked stage."""

    from voyager_flyby.db import connect
    from voyager_flyby.pipeline import status as pipeline_status

    connection = connect()
    try:
        rows = pipeline_status(connection)
    finally:
        connection.close()
    print(f"{'stage':<12} {'done':>10} {'pending':>10}")
    for name, done, pending in rows:
        print(f"{name:<12} {done:>10} {pending:>10}")


def _notebook(context: Context, stage: str) -> None:
    context.run(
        f"uv run marimo edit src/analysis/notebook_{stage}.py",
        pty=True,
    )


@task(pre=[ingest])
def notebook_ingest(context: Context) -> None:
    """Launch the ingest diagnostic notebook."""

    _notebook(context, "ingest")


@task(pre=[qc])
def notebook_qc(context: Context) -> None:
    """Launch the QC diagnostic notebook."""

    _notebook(context, "qc")


@task(pre=[opus])
def notebook_opus(context: Context) -> None:
    """Launch the OPUS diagnostic notebook."""

    _notebook(context, "opus")


@task(pre=[horizons])
def notebook_horizons(context: Context) -> None:
    """Launch the Horizons diagnostic notebook."""

    _notebook(context, "horizons")


@task(pre=[normalize])
def notebook_normalize(context: Context) -> None:
    """Launch the normalization diagnostic notebook."""

    _notebook(context, "normalize")


@task(pre=[cog])
def notebook_cog(context: Context) -> None:
    """Launch the CoG diagnostic notebook."""

    _notebook(context, "cog")


logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
