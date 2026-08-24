"""Invoke task runner (replaces Makefiles).

Stage tasks declare and run their dependencies via the pipeline dependency
graph (pipeline.run_with_deps): running `inv normalize` first runs ingest and
qc, each a cheap no-op when already complete. Notebook tasks only launch the
notebook; they do not force a (possibly hours-long) pipeline run first — run
the stage task yourself if its data is missing.
"""

from invoke import task


def _connect():
    from voyager_flyby import db

    return db.connect()


def _run_stage(name: str) -> None:
    from voyager_flyby import pipeline

    pipeline.run_with_deps(_connect(), name)


@task
def ingest(c):
    """Run the ingest stage (PDS archives -> image_metadata + pickles)."""
    _run_stage("ingest")


@task
def qc(c):
    """Run QC (sets is_hand_flagged_bad / is_saturn_target / is_used)."""
    _run_stage("qc")


@task
def opus(c):
    """Run OPUS geometry fetch + parse-and-load."""
    _run_stage("opus")


@task
def horizons(c):
    """Run Horizons state fetch + parse-and-load."""
    _run_stage("horizons")


@task
def normalize(c):
    """Run the low-fi histogram normalizer."""
    _run_stage("normalize")


@task
def cog(c):
    """Run the center-of-gravity stage."""
    _run_stage("cog")


@task
def spice(c):
    """Run the SPICE geometry stage (kernel capture + per-image geometry)."""
    _run_stage("spice")


@task(name="saturn-centered-scaled")
def saturn_centered_scaled(c):
    """Run the scale-continuity stage (per-frame zoom + paste offset)."""
    _run_stage("saturn_centered_scaled")


@task(name="run-all")
def run_all(c):
    """Run every stage through cog in dependency order."""
    from voyager_flyby import pipeline

    conn = _connect()
    for name in pipeline.registry():
        pipeline.run_with_deps(conn, name)


@task
def export(c, name="basic", annotate=False, compare=False, limit=None, since=None, until=None):
    """Run the untracked export: PNG frames + video.

    Recipes: basic (source-centered), saturn_centered (Saturn pinned to the
    canvas centre), saturn_centered_scaled (also rescaled so apparent size is
    continuous across the camera transitions), saturn_stabilized (also rotated
    to hold Saturn's tilt constant). --compare renders two recipes over one
    identical frame list; --limit N, --since and --until (YYYY-MM-DD) narrow the
    frame list for a quick look.

    Frames whose filter is in config.EXPORT_EXCLUDED_FILTERS never appear.
    """
    from voyager_flyby.export import run_export

    run_export(
        name,
        annotate=annotate,
        compare=compare,
        limit=int(limit) if limit is not None else None,
        since=since,
        until=until,
    )


@task(name="bad-image-triage")
def bad_image_triage(c, out=None):
    """Render every hand-flagged (and known-bad-pointing) frame five ways for review.

    Writes output/bad_image_triage/{class}/{product_id}.png plus an index.csv
    with a blank `verdict` column to hand-label. Reads the curated lists and the
    image cache; writes nothing back to either.

    Depends on ingest only (it needs the pickles), and deliberately not on qc:
    the whole point is to look at frames qc has already excluded.
    """
    from pathlib import Path

    from voyager_flyby import config, triage

    _run_stage("ingest")
    out_dir = Path(out) if out else config.REPO_ROOT / "output/bad_image_triage"
    counts = triage.run(_connect(), out_dir)
    total = sum(counts.values())
    print(f"\n[triage] {total} frames -> {out_dir}")
    for cls, n in sorted(counts.items(), key=lambda kv: -kv[1]):
        print(f"  {cls:<12} {n:>4}   {triage.CLASS_NOTES[cls]}")


@task
def lint(c, fix=False):
    """Check formatting and lint (ruff). --fix applies safe fixes and formats.

    pre-commit runs the same checks on every commit; this is for running them
    on demand, e.g. before a long build.
    """
    if fix:
        c.run("uv run ruff check --fix src tests tasks.py", pty=True, warn=True)
        c.run("uv run ruff format src tests tasks.py", pty=True)
    else:
        c.run("uv run ruff check src tests tasks.py", pty=True, warn=True)
        c.run("uv run ruff format --check src tests tasks.py", pty=True, warn=True)


@task
def test(c, integration=False, cov=False):
    """Run the test suite. --integration includes the network/DB/kernel tests."""
    cmd = "uv run pytest"
    if integration:
        cmd += ' -m ""'
    if cov:
        cmd += " --cov"
    c.run(cmd, pty=True)


@task(name="mark-dirty", positional=["stage"])
def mark_dirty(c, stage, product=None, cascade=False):
    """Delete pipeline_state rows so work is redone (optionally one product / cascading)."""
    from voyager_flyby import pipeline

    deleted = pipeline.mark_dirty(_connect(), stage, product_id=product, cascade=cascade)
    for name, count in deleted.items():
        print(f"marked dirty: {name} ({count} state rows deleted)")


@task
def status(c):
    """Per-stage counts of done vs pending."""
    from voyager_flyby import db

    conn = _connect()
    tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}

    def count(sql: str) -> int:
        return conn.execute(sql).fetchone()[0]

    total = count("SELECT COUNT(*) FROM image_metadata") if "image_metadata" in tables else 0
    used = (
        count("SELECT COUNT(*) FROM image_metadata WHERE is_used = 1")
        if "image_metadata" in tables
        else 0
    )
    inputs = {
        "ingest": total,
        "qc": total,
        "opus": total,
        "horizons": 1,
        "normalize": used,
        "cog": used,
        "spice": used,
        "saturn_centered_scaled": used,
    }
    print(f"{'stage':<10} {'done':>8} {'pending':>8}")
    for stage, n_input in inputs.items():
        done = len(db.done_ids(conn, stage))
        print(f"{stage:<10} {done:>8} {max(n_input - done, 0):>8}")
    print(
        "\nnote: ingest 'pending' counts against products discovered so far; "
        "archives not yet scanned contribute nothing until read."
    )
    if "spice_geometry" in tables:
        from voyager_flyby.stages.spice import coverage_summary

        print()
        print(coverage_summary(conn))


def _notebook(c, stage: str) -> None:
    c.run(f"uv run marimo edit src/analysis/notebook_{stage}.py", pty=True)


@task(name="notebook-ingest")
def notebook_ingest(c):
    """Launch the ingest diagnostics notebook."""
    _notebook(c, "ingest")


@task(name="notebook-qc")
def notebook_qc(c):
    """Launch the QC diagnostics notebook."""
    _notebook(c, "qc")


@task(name="notebook-opus")
def notebook_opus(c):
    """Launch the OPUS geometry diagnostics notebook."""
    _notebook(c, "opus")


@task(name="notebook-horizons")
def notebook_horizons(c):
    """Launch the Horizons trajectory diagnostics notebook."""
    _notebook(c, "horizons")


@task(name="notebook-normalize")
def notebook_normalize(c):
    """Launch the normalizer diagnostics notebook."""
    _notebook(c, "normalize")


@task(name="notebook-cog")
def notebook_cog(c):
    """Launch the center-of-gravity diagnostics notebook."""
    _notebook(c, "cog")


@task(name="notebook-spice")
def notebook_spice(c):
    """Launch the SPICE geometry diagnostics notebook."""
    _notebook(c, "spice")
