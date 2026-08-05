"""Invoke entry points for project verification and pipeline operations."""

import sqlite3
from collections.abc import Callable
from contextlib import closing

from invoke import Context, task

from voyager_flyby.db import connect
from voyager_flyby.export import ExportResult, export_recipe
from voyager_flyby.pipeline import DirtyResult, Pipeline, StageRun, StageStatus

type Output = Callable[[str], None]


def _build_pipeline() -> Pipeline:
    """Build the pipeline from the stage registry when stages are available."""
    from voyager_flyby import stages

    factory = getattr(stages, "build_pipeline", None)
    if factory is None:
        raise RuntimeError(
            "pipeline stage registry is not available; implement the stage tasks first"
        )
    return factory()


def run_mark_dirty(
    pipeline: Pipeline,
    connection: sqlite3.Connection,
    stage: str,
    *,
    product: str | None = None,
    cascade: bool = False,
    output: Output = print,
) -> DirtyResult:
    """Dirty pipeline state and print per-stage deletion counts."""
    if not stage.strip():
        raise ValueError("stage must not be empty")
    if product is not None and not product.strip():
        raise ValueError("product must not be empty")

    result = pipeline.mark_dirty(
        connection,
        stage,
        product_id=product,
        cascade=cascade,
    )
    for affected_stage, deleted in result.deleted_by_stage:
        output(f"{affected_stage}: deleted {deleted} completion row(s)")
    output(f"total deleted: {result.total_deleted}")
    return result


def run_status(
    pipeline: Pipeline,
    connection: sqlite3.Connection,
    *,
    output: Output = print,
) -> tuple[StageStatus, ...]:
    """Print and return completion status for every registered stage."""
    statuses = pipeline.status(connection)
    output("stage done pending total missing_artifacts")
    for status_value in statuses:
        missing = ",".join(status_value.missing_artifacts) or "-"
        output(
            f"{status_value.stage} {status_value.done} {status_value.pending} "
            f"{status_value.total} {missing}"
        )
    return statuses


def run_ingest(
    pipeline: Pipeline,
    connection: sqlite3.Connection,
    *,
    output: Output = print,
) -> tuple[StageRun, ...]:
    """Run ingest and print the number of products considered pending."""
    runs = pipeline.run(connection, "ingest")
    for run in runs:
        output(f"{run.stage}: processed {len(run.processed_product_ids)} product(s)")
    return runs


def run_stage(
    pipeline: Pipeline,
    connection: sqlite3.Connection,
    stage: str,
    *,
    output: Output = print,
) -> tuple[StageRun, ...]:
    """Run a registered stage and report it and any pipeline dependencies."""
    runs = pipeline.run(connection, stage)
    for run in runs:
        output(f"{run.stage}: processed {len(run.processed_product_ids)} product(s)")
    return runs


def run_export(
    connection: sqlite3.Connection,
    *,
    name: str = "basic",
    annotate: bool = False,
    output: Output = print,
) -> ExportResult:
    """Run an untracked export recipe and report its output directory."""
    result = export_recipe(connection, name, annotate=annotate)
    output(f"export {name}: wrote {result.frame_count} frame(s) to {result.run_dir}")
    return result


def run_notebook(context: Context, notebook_path: str) -> None:
    """Launch one diagnostic notebook at its repository-relative path."""
    context.run(f"uv run marimo edit {notebook_path}", pty=True)


@task
def test(context: Context) -> None:
    """Run the complete offline test suite."""
    context.run('uv run pytest -m "not integration"', pty=True)


@task
def coverage(context: Context) -> None:
    """Run the offline suite with the configured coverage threshold."""
    context.run(
        'uv run pytest -m "not integration" '
        "--cov=voyager_flyby --cov-report=term-missing --cov-fail-under=90",
        pty=True,
    )


@task
def lint(context: Context) -> None:
    """Check lint and formatting without changing files."""
    context.run("uv run ruff check .", pty=True)
    context.run("uv run ruff format --check .", pty=True)


@task(pre=[lint, test, coverage])
def check(_context: Context) -> None:
    """Run all verification tasks."""


@task(name="mark-dirty", positional=["stage"])
def mark_dirty(
    _context: Context,
    stage: str,
    product: str | None = None,
    cascade: bool = False,
) -> None:
    """Delete completion state for a stage and optional product/dependents."""
    pipeline = _build_pipeline()
    with closing(connect()) as connection:
        run_mark_dirty(
            pipeline,
            connection,
            stage,
            product=product,
            cascade=cascade,
            output=print,
        )


@task
def status(_context: Context) -> None:
    """Show done and pending counts for every tracked stage."""
    pipeline = _build_pipeline()
    with closing(connect()) as connection:
        run_status(pipeline, connection, output=print)


@task
def ingest(_context: Context) -> None:
    """Run the ingest stage."""
    pipeline = _build_pipeline()
    with closing(connect()) as connection:
        run_ingest(pipeline, connection, output=print)


@task(pre=[ingest])
def qc(_context: Context) -> None:
    """Run quality control after ingest."""
    pipeline = _build_pipeline()
    with closing(connect()) as connection:
        run_stage(pipeline, connection, "qc", output=print)


@task(pre=[ingest])
def opus(_context: Context) -> None:
    """Fetch and load OPUS geometry after ingest."""
    pipeline = _build_pipeline()
    with closing(connect()) as connection:
        run_stage(pipeline, connection, "opus", output=print)


@task(pre=[ingest])
def horizons(_context: Context) -> None:
    """Fetch and load Horizons state after ingest."""
    pipeline = _build_pipeline()
    with closing(connect()) as connection:
        run_stage(pipeline, connection, "horizons", output=print)


@task(pre=[ingest, qc])
def normalize(_context: Context) -> None:
    """Measure normalization thresholds after ingest and quality control."""
    pipeline = _build_pipeline()
    with closing(connect()) as connection:
        run_stage(pipeline, connection, "normalize", output=print)


@task(pre=[ingest, qc])
def cog(_context: Context) -> None:
    """Compute center-of-gravity diagnostics after ingest and quality control."""
    pipeline = _build_pipeline()
    with closing(connect()) as connection:
        run_stage(pipeline, connection, "cog", output=print)


@task(pre=[ingest, qc, normalize])
def export(
    _context: Context,
    name: str = "basic",
    annotate: bool = False,
) -> None:
    """Run a named, untracked export recipe after its tracked prerequisites."""
    with closing(connect()) as connection:
        run_export(
            connection,
            name=name,
            annotate=annotate,
            output=print,
        )


@task(name="run-all", pre=[ingest, qc, opus, horizons, normalize, cog])
def run_all(_context: Context) -> None:
    """Run every tracked stage serially in deterministic dependency order."""


@task(name="notebook-ingest", pre=[ingest])
def notebook_ingest(context: Context) -> None:
    """Run ingest, then launch its Marimo diagnostic notebook."""
    run_notebook(context, "src/analysis/notebook_ingest.py")


@task(name="notebook-qc", pre=[qc])
def notebook_qc(context: Context) -> None:
    """Run quality control, then launch its Marimo diagnostic notebook."""
    run_notebook(context, "src/analysis/notebook_qc.py")


@task(name="notebook-opus", pre=[opus])
def notebook_opus(context: Context) -> None:
    """Run OPUS, then launch its Marimo diagnostic notebook."""
    run_notebook(context, "src/analysis/notebook_opus.py")


@task(name="notebook-horizons", pre=[horizons])
def notebook_horizons(context: Context) -> None:
    """Run Horizons, then launch its Marimo diagnostic notebook."""
    run_notebook(context, "src/analysis/notebook_horizons.py")


@task(name="notebook-normalize", pre=[normalize])
def notebook_normalize(context: Context) -> None:
    """Run normalization, then launch its Marimo diagnostic notebook."""
    run_notebook(context, "src/analysis/notebook_normalize.py")


@task(name="notebook-cog", pre=[cog])
def notebook_cog(context: Context) -> None:
    """Run CoG, then launch its Marimo diagnostic notebook."""
    run_notebook(context, "src/analysis/notebook_cog.py")
