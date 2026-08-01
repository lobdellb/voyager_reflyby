"""Invoke task runner for the Voyager flyby pipeline."""

from __future__ import annotations

import logging

from invoke import Collection, task

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)


def _run_stage(name: str, **kwargs):
    from voyager_flyby.pipeline import run_stage

    return run_stage(name, **kwargs)


@task
def ingest(c):
    """Run the ingest stage."""
    _run_stage("ingest")


@task(pre=[ingest])
def qc(c):
    """Run QC (depends on ingest)."""
    _run_stage("qc")


@task(pre=[ingest])
def opus(c):
    """Run OPUS fetch + parse-and-load (depends on ingest)."""
    _run_stage("opus")


@task(pre=[ingest])
def horizons(c):
    """Run Horizons fetch + parse-and-load (depends on ingest)."""
    _run_stage("horizons")


@task(pre=[qc])
def normalize(c):
    """Run histogram normalizer (depends on ingest + qc)."""
    _run_stage("normalize")


@task(pre=[qc])
def cog(c):
    """Run center-of-gravity stage (depends on ingest + qc)."""
    _run_stage("cog")


@task
def run_all(c):
    """Run all stages (ingest..cog, including opus/horizons/normalize) in dep order."""
    from voyager_flyby.pipeline import run_all as _run_all

    _run_all()


@task
def export(c, name="basic", annotate=False):
    """Run untracked export recipe (ensures normalize + deps first)."""
    from voyager_flyby import db
    from voyager_flyby.export import export_basic
    from voyager_flyby.pipeline import run_stage

    run_stage("ingest")
    run_stage("qc")
    run_stage("normalize")

    conn = db.connect()
    try:
        db.ensure_schema(conn)
        out = export_basic(conn, name=name, annotate=annotate)
        print(f"export written to {out}")
    finally:
        conn.close()


@task
def mark_dirty(c, stage, product=None, cascade=False):
    """Dirty a stage: inv mark-dirty <stage> [--product=PID] [--cascade]."""
    from voyager_flyby import db
    from voyager_flyby.pipeline import mark_dirty as _mark_dirty

    conn = db.connect()
    try:
        db.ensure_schema(conn)
        counts = _mark_dirty(conn, stage, product, cascade=cascade)
        for s, n in counts.items():
            print(f"{s}: deleted {n} pipeline_state row(s)")
    finally:
        conn.close()


@task
def status(c):
    """Per-stage counts of done vs pending."""
    from voyager_flyby import db
    from voyager_flyby.pipeline import get_stage, list_stages

    conn = db.connect()
    try:
        db.ensure_schema(conn)
        for name in sorted(list_stages()):
            stage = get_stage(name)
            done = conn.execute(
                "SELECT COUNT(*) AS n FROM pipeline_state WHERE stage = ?",
                (name,),
            ).fetchone()["n"]
            if stage.stage_scoped:
                pending = 0 if done else 1
                print(f"{name:12s}  done={done}  pending={pending}  (stage-scoped)")
                continue
            if name == "ingest":
                expected = conn.execute("SELECT COUNT(*) AS n FROM image_metadata").fetchone()["n"]
                # pending unknown until scanned; show done only if no metadata yet
                print(f"{name:12s}  done={done}  metadata_rows={expected}")
            elif name == "qc":
                expected = conn.execute("SELECT COUNT(*) AS n FROM image_metadata").fetchone()["n"]
                print(f"{name:12s}  done={done}  pending={max(0, expected - done)}")
            elif name in ("normalize", "cog"):
                expected = conn.execute(
                    "SELECT COUNT(*) AS n FROM image_metadata WHERE is_used = 1"
                ).fetchone()["n"]
                print(f"{name:12s}  done={done}  pending={max(0, expected - done)}")
            elif name == "opus":
                expected = conn.execute("SELECT COUNT(*) AS n FROM image_metadata").fetchone()["n"]
                print(f"{name:12s}  done={done}  pending={max(0, expected - done)}")
            else:
                print(f"{name:12s}  done={done}")
    finally:
        conn.close()


def _notebook_task(notebook_stem: str):
    @task(name=f"notebook-{notebook_stem}")
    def _nb(c):
        path = f"src/analysis/notebook_{notebook_stem}.py"
        c.run(f"uv run marimo edit {path}", pty=True)

    return _nb


notebook_ingest = _notebook_task("ingest")
notebook_qc = _notebook_task("qc")
notebook_opus = _notebook_task("opus")
notebook_horizons = _notebook_task("horizons")
notebook_normalize = _notebook_task("normalize")
notebook_cog = _notebook_task("cog")

ns = Collection(
    ingest,
    qc,
    opus,
    horizons,
    normalize,
    cog,
    run_all,
    export,
    mark_dirty,
    status,
    notebook_ingest,
    notebook_qc,
    notebook_opus,
    notebook_horizons,
    notebook_normalize,
    notebook_cog,
)
