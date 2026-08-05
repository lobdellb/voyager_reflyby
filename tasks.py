"""Operator-facing Invoke entry points for the Voyager flyby pipeline.

Component imports stay lazy so command discovery never opens the database or
imports notebook dependencies. Invoke executes every dependency synchronously;
there is intentionally no stage concurrency here.
"""

from importlib import import_module
from pathlib import Path

from invoke import task
from invoke.exceptions import Exit


def _component_callable(module_name, callable_name="run"):
    """Load a component only when its Invoke task executes."""
    try:
        module = import_module(module_name)
    except ModuleNotFoundError as exc:
        if exc.name != module_name:
            raise
        raise Exit(f"component not implemented: {module_name}", code=1) from exc

    try:
        return getattr(module, callable_name)
    except AttributeError as exc:
        raise Exit(
            f"component not implemented: {module_name}.{callable_name}", code=1
        ) from exc


@task
def ingest(_context):
    """Ingest ISS GEOMED labels and images."""
    _component_callable("voyager_flyby.stages.ingest")()


@task(pre=[ingest])
def qc(_context):
    """Apply image usability quality-control rules."""
    _component_callable("voyager_flyby.stages.qc")()


@task(pre=[ingest])
def opus(_context):
    """Fetch and load OPUS geometry."""
    _component_callable("voyager_flyby.stages.opus")()


@task(pre=[ingest])
def horizons(_context):
    """Fetch and load JPL Horizons state vectors."""
    _component_callable("voyager_flyby.stages.horizons")()


@task(pre=[ingest, qc])
def normalize(_context):
    """Calculate histogram normalization thresholds."""
    _component_callable("voyager_flyby.stages.normalize")()


@task(pre=[ingest, qc])
def cog(_context):
    """Calculate center-of-gravity diagnostics."""
    _component_callable("voyager_flyby.stages.cog")()


@task(name="run-all", pre=[qc, opus, horizons, normalize, cog])
def run_all(_context):
    """Run all tracked stages in deterministic serial order."""


@task(
    pre=[normalize],
    help={"name": "Named export recipe", "annotate": "Annotate frames"},
)
def export(_context, name="basic", annotate=False):
    """Render and compile a named export recipe."""
    if name != "basic":
        raise Exit(f"unknown export recipe {name!r}; available recipes: basic", code=1)
    _component_callable("voyager_flyby.export")(name=name, annotate=annotate)


@task(
    name="mark-dirty",
    positional=["stage"],
    help={"product": "Limit dirtying to one product", "cascade": "Include descendants"},
)
def mark_dirty(_context, stage, product=None, cascade=False):
    """Remove stage completion markers."""
    pipeline = import_module("voyager_flyby.pipeline")
    try:
        removed = pipeline.mark_dirty(stage, product_id=product, cascade=cascade)
        descendants = pipeline.transitive_dependents(stage) if cascade else ()
    except ValueError as exc:
        raise Exit(str(exc), code=1) from exc

    if cascade:
        included = ", ".join(descendants) if descendants else "none"
        print(f"cascade descendants: {included}")
    print(f"removed markers: {len(removed)}")
    for marker in removed:
        product_label = marker.product_id or "<stage-scoped>"
        print(f"removed stage={marker.stage} product={product_label}")


@task
def status(_context):
    """Show done and pending counts for every stage."""
    db = import_module("voyager_flyby.db")
    pipeline = import_module("voyager_flyby.pipeline")
    ingest_stage = import_module("voyager_flyby.stages.ingest")
    qc_stage = import_module("voyager_flyby.stages.qc")
    opus_stage = import_module("voyager_flyby.stages.opus")
    horizons_stage = import_module("voyager_flyby.stages.horizons")
    normalize_stage = import_module("voyager_flyby.stages.normalize")
    cog_stage = import_module("voyager_flyby.stages.cog")

    connection = db.connect()
    try:
        eligibility = {
            "ingest": ingest_stage.eligible_product_ids(connection),
            "qc": qc_stage.eligible_product_ids(connection),
            "opus": opus_stage.eligible_product_ids(connection),
            "horizons": None,
            "normalize": normalize_stage.eligible_product_ids(connection),
            "cog": cog_stage.eligible_product_ids(connection),
        }
        artifact_checks = {
            "ingest": lambda product_id: ingest_stage.image_path(product_id).is_file(),
            "opus": lambda product_id: opus_stage.cache_path(product_id).is_file(),
            "horizons": lambda _product_id: horizons_stage.cache_path().is_file(),
        }
        rows = pipeline.pipeline_status(
            connection,
            eligibility,
            artifact_checks=artifact_checks,
        )
    finally:
        connection.close()

    for row in rows:
        scope = "singleton (product_id='')" if row.scope == "singleton" else "product"
        print(
            f"{row.stage}: scope={scope} done={row.done} "
            f"pending={row.pending} total={row.total}"
        )


def _launch_notebook(notebook_name):
    """Launch a diagnostic notebook after verifying its component exists."""
    notebook = Path("src/analysis") / f"notebook_{notebook_name}.py"
    if not notebook.is_file():
        raise Exit(f"component not implemented: {notebook}", code=1)
    return _component_callable("subprocess", "run")(
        ["uv", "run", "marimo", "edit", str(notebook)], check=True
    )


@task(name="notebook-ingest", pre=[ingest])
def notebook_ingest(_context):
    """Launch the ingest diagnostic notebook."""
    _launch_notebook("ingest")


@task(name="notebook-qc", pre=[qc])
def notebook_qc(_context):
    """Launch the QC diagnostic notebook."""
    _launch_notebook("qc")


@task(name="notebook-opus", pre=[opus])
def notebook_opus(_context):
    """Launch the OPUS diagnostic notebook."""
    _launch_notebook("opus")


@task(name="notebook-horizons", pre=[horizons])
def notebook_horizons(_context):
    """Launch the Horizons diagnostic notebook."""
    _launch_notebook("horizons")


@task(name="notebook-normalize", pre=[normalize])
def notebook_normalize(_context):
    """Launch the normalization diagnostic notebook."""
    _launch_notebook("normalize")


@task(name="notebook-cog", pre=[cog])
def notebook_cog(_context):
    """Launch the CoG diagnostic notebook."""
    _launch_notebook("cog")
