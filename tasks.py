import os
from invoke import task
from voyager_flyby.db import get_connection, init_db
import voyager_flyby.config as config

def get_db_conn():
    os.makedirs(os.path.dirname(config.DB_PATH), exist_ok=True)
    conn = get_connection(config.DB_PATH)
    init_db(conn)
    return conn

@task
def ingest(ctx):
    """Run the ingest stage: parse PVL labels and decode VICAR images."""
    from voyager_flyby.stages.ingest import IngestStage
    conn = get_db_conn()
    stage = IngestStage()
    stage.run(conn)

@task(pre=[ingest])
def qc(ctx):
    """Run the QC stage: mark target and bad products."""
    from voyager_flyby.stages.qc import QCStage
    conn = get_db_conn()
    stage = QCStage()
    stage.run(conn)

@task(pre=[ingest])
def opus(ctx):
    """Run the OPUS geometry stage: download and load ring geometry."""
    from voyager_flyby.stages.opus import OPUSStage
    conn = get_db_conn()
    stage = OPUSStage()
    stage.run(conn)

@task(pre=[ingest])
def horizons(ctx):
    """Run the Horizons state stage: download and load V1 vectors relative to Saturn."""
    from voyager_flyby.stages.horizons import HorizonsStage
    conn = get_db_conn()
    stage = HorizonsStage()
    stage.run(conn)

@task(pre=[ingest, qc])
def normalize(ctx):
    """Run the low-fi normalization stage: compute pixel intensity percentiles."""
    from voyager_flyby.stages.normalize import NormalizeStage
    conn = get_db_conn()
    stage = NormalizeStage()
    stage.run(conn)

@task(pre=[ingest, qc])
def cog(ctx):
    """Run the CoG stage: compute intensity-weighted image centroids and spreads."""
    from voyager_flyby.stages.cog import CoGStage
    conn = get_db_conn()
    stage = CoGStage()
    stage.run(conn)

@task(pre=[ingest, qc, opus, horizons, normalize, cog])
def run_all(ctx):
    """Run the entire pipeline in dependency order."""
    print("All stages executed successfully in order.")

@task
def export(ctx, name="basic", annotate=False):
    """Compile and export time-lapsed images and video."""
    from voyager_flyby.export import run_export
    run_export(name, annotate)

@task
def mark_dirty(ctx, stage, product="", cascade=False):
    """Mark a stage (and optionally a product) dirty. Use --cascade to clear downstream dependencies."""
    from voyager_flyby.pipeline import mark_stage_dirty
    conn = get_db_conn()
    cleared = mark_stage_dirty(conn, stage, product, cascade)
    print(f"Cleared {cleared} pipeline state records for stage '{stage}' (product: '{product}', cascade: {cascade}).")

@task
def status(ctx):
    """Print current pipeline execution status counts."""
    conn = get_db_conn()
    
    total_imgs = conn.execute("SELECT COUNT(*) as c FROM image_metadata").fetchone()["c"]
    used_imgs = conn.execute("SELECT COUNT(*) as c FROM image_metadata WHERE is_used = 1").fetchone()["c"]
    
    print("=" * 40)
    print("VOYAGER PIPELINE STATUS REPORT")
    print("=" * 40)
    print(f"Total ingested images in metadata: {total_imgs}")
    print(f"Used images (QC Saturn targets):    {used_imgs}")
    print("-" * 40)
    
    stages = ["ingest", "qc", "opus", "horizons", "normalize", "cog"]
    for s in stages:
        if s == "horizons":
            # Horizons is stage-scoped (single product_id = '')
            done = conn.execute("SELECT COUNT(*) as c FROM pipeline_state WHERE stage = 'horizons' AND product_id = ''").fetchone()["c"]
            pct = 100 if done else 0
            status_str = f"COMPLETED (1/1)" if done else "PENDING (0/1)"
        else:
            # Per-product stages
            # Ingest is against all rows. Others are against is_used = 1 rows.
            target_count = total_imgs if s == "ingest" else used_imgs
            done = conn.execute("SELECT COUNT(*) as c FROM pipeline_state WHERE stage = ?", (s,)).fetchone()["c"]
            pct = int((done / target_count) * 100) if target_count > 0 else 0
            status_str = f"{done}/{target_count} ({pct}%)"
            
        print(f"Stage: {s:<12} | Status: {status_str}")
    print("=" * 40)

# Diagnostic Notebooks
def run_notebook(ctx, stage_name):
    nb_path = f"src/analysis/notebook_{stage_name}.py"
    # Ensure dir exists
    os.makedirs(os.path.dirname(nb_path), exist_ok=True)
    if not os.path.exists(nb_path):
        # Create empty placeholder if it doesn't exist yet
        with open(nb_path, "w") as f:
            f.write("import marimo\napp = marimo.App()\n")
    print(f"Launching Marimo edit server for: {nb_path}")
    ctx.run(f"marimo edit {nb_path}", pty=True)

@task
def notebook_ingest(ctx):
    """Launch the ingest stage diagnostic notebook."""
    run_notebook(ctx, "ingest")

@task
def notebook_qc(ctx):
    """Launch the QC stage diagnostic notebook."""
    run_notebook(ctx, "qc")

@task
def notebook_opus(ctx):
    """Launch the OPUS stage diagnostic notebook."""
    run_notebook(ctx, "opus")

@task
def notebook_horizons(ctx):
    """Launch the Horizons stage diagnostic notebook."""
    run_notebook(ctx, "horizons")

@task
def notebook_normalize(ctx):
    """Launch the normalize stage diagnostic notebook."""
    run_notebook(ctx, "normalize")

@task
def notebook_cog(ctx):
    """Launch the CoG stage diagnostic notebook."""
    run_notebook(ctx, "cog")
