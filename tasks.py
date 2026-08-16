"""Invoke entry points for the Voyager flyby pipeline."""

from __future__ import annotations

from pathlib import Path

from invoke import Context, task

from voyager_flyby import config
from voyager_flyby.db import completed_product_ids, connect
from voyager_flyby.export import run as run_export
from voyager_flyby.pipeline import STAGE_DEPENDENCIES
from voyager_flyby.pipeline import mark_dirty as dirty_state
from voyager_flyby.stages import cog as cog_stage
from voyager_flyby.stages import horizons as horizons_stage
from voyager_flyby.stages import ingest as ingest_stage
from voyager_flyby.stages import normalize as normalize_stage
from voyager_flyby.stages import opus as opus_stage
from voyager_flyby.stages import qc as qc_stage


def _report(name: str, stats) -> None:
    print(f"{name}: processed={stats.processed}, skipped={stats.skipped}")


@task
def ingest(_context: Context) -> None:
    """Ingest ISS GEOMED products from source archives."""

    _report("ingest", ingest_stage.run())


@task(pre=[ingest])
def qc(_context: Context) -> None:
    """Apply hand, target, timestamp, and shape quality controls."""

    _report("qc", qc_stage.run())


@task(pre=[ingest])
def opus(_context: Context) -> None:
    """Fetch and load OPUS geometry."""

    _report("opus", opus_stage.run())


@task(pre=[ingest])
def horizons(_context: Context) -> None:
    """Fetch and load Saturn-relative JPL Horizons vectors."""

    _report("horizons", horizons_stage.run())


@task(pre=[ingest, qc])
def normalize(_context: Context) -> None:
    """Calculate low-fi histogram thresholds."""

    _report("normalize", normalize_stage.run())


@task(pre=[ingest, qc])
def cog(_context: Context) -> None:
    """Calculate intensity-weighted center-of-gravity diagnostics."""

    _report("cog", cog_stage.run())


@task(pre=[ingest, qc, opus, horizons, normalize, cog])
def run_all(_context: Context) -> None:
    """Run all tracked stages in dependency order."""


@task(name="export", pre=[normalize])
def export_task(
    _context: Context,
    name: str = "basic",
    annotate: bool = False,
) -> None:
    """Render and compile a named export recipe."""

    path = run_export(name=name, annotate=annotate)
    print(path)


@task(name="mark-dirty")
def mark_dirty_task(
    _context: Context,
    stage: str,
    product: str | None = None,
    cascade: bool = False,
) -> None:
    """Remove stage completion state for all work or one product."""

    connection = connect()
    try:
        deleted = dirty_state(
            connection,
            stage,
            product_id=product,
            cascade=cascade,
        )
    finally:
        connection.close()
    for affected_stage, count in deleted.items():
        print(f"{affected_stage}: dirtied={count}")


@task
def status(_context: Context) -> None:
    """Report effective done and pending counts for every stage."""

    connection = connect()
    try:
        metadata = (
            {
                row["product_id"]: bool(row["is_used"])
                for row in connection.execute(
                    "SELECT product_id, is_used FROM image_metadata"
                )
            }
            if _table_exists(connection, "image_metadata")
            else {}
        )
        for stage in STAGE_DEPENDENCIES:
            inputs = (
                {""}
                if stage == "horizons" and metadata
                else (
                    {product_id for product_id, used in metadata.items() if used}
                    if stage in {"normalize", "cog"}
                    else set(metadata)
                )
            )
            completed = completed_product_ids(connection, stage)
            effective = {
                product_id
                for product_id in completed & inputs
                if _artifact_available(stage, product_id)
            }
            print(f"{stage}: done={len(effective)}, pending={len(inputs - effective)}")
    finally:
        connection.close()


def _artifact_available(stage: str, product_id: str) -> bool:
    if stage == "ingest":
        return (config.IMAGES_DIR / f"{product_id}.pkl").is_file()
    if stage == "opus":
        return (config.EXTERNAL_DIR / "opus" / f"{product_id}.json").is_file()
    if stage == "horizons":
        return (config.EXTERNAL_DIR / "horizons/state.txt").is_file()
    return True


def _table_exists(connection, table: str) -> bool:
    return (
        connection.execute(
            """
        SELECT 1 FROM sqlite_master
        WHERE type = 'table' AND name = ?
        """,
            (table,),
        ).fetchone()
        is not None
    )


def _notebook_task(stage_task, stage: str):
    @task(name=f"notebook-{stage}", pre=[stage_task])
    def launch(context: Context) -> None:
        path = Path("src/analysis") / f"notebook_{stage}.py"
        context.run(f"uv run marimo edit {path}", pty=True)

    return launch


notebook_ingest = _notebook_task(ingest, "ingest")
notebook_qc = _notebook_task(qc, "qc")
notebook_opus = _notebook_task(opus, "opus")
notebook_horizons = _notebook_task(horizons, "horizons")
notebook_normalize = _notebook_task(normalize, "normalize")
notebook_cog = _notebook_task(cog, "cog")


@task
def lint(context: Context) -> None:
    """Run Ruff checks and formatting validation."""

    context.run("uv run ruff format --check .")
    context.run("uv run ruff check .")


@task
def test(context: Context) -> None:
    """Run the deterministic test suite."""

    context.run("uv run pytest")


@task
def coverage(context: Context) -> None:
    """Run tests with package and notebook coverage."""

    context.run(
        "uv run pytest --cov=voyager_flyby --cov=analysis --cov-report=term-missing"
    )
