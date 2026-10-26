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


@task
def register(c):
    """Run frame-to-frame registration (residual pointing correction)."""
    _run_stage("register")


@task(name="register-jump")
def register_jump(c):
    """Run the register-jump stage (persists e/delta_e/attribution per frame).

    Pure arithmetic over register/saturn_centered_scaled/image_cog -- no image
    loads, seconds for the whole archive. Feeds `inv register-jump-triage`.
    """
    _run_stage("register_jump")


@task(name="run-all")
def run_all(c):
    """Run every stage in dependency order (ingest through register).

    Each stage runs exactly ONCE. Calling run_with_deps per stage instead would
    re-run every upstream stage for each downstream one -- ingest seven times over
    -- and a completed stage is only *nearly* free: ingest still re-verifies every
    archive against the database, which is minutes of work to conclude there is
    nothing to do.
    """
    from voyager_flyby import pipeline

    conn = _connect()
    stages = pipeline.registry()
    order: list[str] = []
    for name in stages:
        for dep in pipeline.dependency_order(stages, name):
            if dep not in order:
                order.append(dep)
    for name in order:
        print(f"[pipeline] running stage: {name}")
        stages[name].run(conn)


# Stages whose output depends on qc's verdicts, and the tables they own. Dropping
# these is how a rebuild starts from nothing: mark-dirty alone leaves rows for
# products that are no longer is_used, and those orphans are what make
# "rows == is_used" assertions fail.
DERIVED = {
    "qc": None,  # mutates image_metadata in place; no table of its own
    "normalize": "histogram_norm",
    "cog": "image_cog",
    "spice": "spice_geometry",
    "saturn_centered_scaled": "saturn_centered_scaled",
    "register": "register",
    "register_jump": "register_jump",
}


@task(name="reset-derived")
def reset_derived(c, yes=False):
    """Drop every table derived from qc's verdicts, so the next run rebuilds them.

    Deliberately does NOT touch ingest (image_metadata and the pickles are
    expensive and independent of the labels), opus_geometry, horizons_state or
    spice_kernels (functions of cached external responses, not of is_used).

    Destructive: prints what it would do unless --yes is given.
    """
    from voyager_flyby import db

    conn = _connect()
    tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    plan = [(stage, table) for stage, table in DERIVED.items()]
    for stage, table in plan:
        state = len(db.done_ids(conn, stage))
        rows = (
            conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            if table and table in tables
            else 0
        )
        what = f"drop {table} ({rows} rows)" if table and table in tables else "no table"
        print(f"  {stage:<24} {what}, clear {state} pipeline_state row(s)")
    if not yes:
        print("\nnothing done. re-run with --yes to actually drop them.")
        return
    for stage, table in plan:
        if table and table in tables:
            conn.execute(f"DROP TABLE {table}")
        db.clear_state(conn, stage)
    conn.commit()
    print("\ndropped. run `inv run-all` to rebuild.")


@task
def export(
    c,
    name="basic",
    annotate=True,
    triage=False,
    compare=False,
    limit=None,
    since=None,
    until=None,
    resume=None,
):
    """Run the untracked export: PNG frames + video.

    Recipes: basic (source-centered), saturn_centered (Saturn pinned to the
    canvas centre), saturn_centered_scaled (also rescaled so apparent size is
    continuous across the camera transitions), saturn_stabilized (also rotated
    to hold Saturn's tilt constant). --compare renders two recipes over one
    identical frame list; --limit N, --since and --until (YYYY-MM-DD) narrow the
    frame list for a quick look.

    Annotation (frame/time/product_id, small caption, meant to be read paused)
    is ON BY DEFAULT as of turn 21 -- every frame the user reviews needs to
    be identifiable without a second lookup. Pass --no-annotate for a clean
    render with nothing burned in. --triage draws a bigger, background-boxed
    version of the same caption, meant to be read while scrubbing, plus a
    FALLBACK/CLIPPED flag whenever this loop's own placement fallback or
    edge-clipping fired for that frame -- built for: watch the video, note a
    problem frame's number and product_id, then look that product_id up
    (`frames.csv` in the run directory, or the `notebook-centering` frame
    selector) to see what happened. --triage implies annotation is on even with
    --no-annotate.

    --resume DIR re-enters an existing run directory and renders only the frames
    whose PNGs are missing, then encodes. For an interrupted render: a full one
    is ~35 minutes and restarting from zero never finishes on a machine that
    cannot hold the process that long.

    Frames whose filter is in config.EXPORT_EXCLUDED_FILTERS never appear.
    """
    from voyager_flyby.export import run_export

    run_export(
        name,
        annotate=annotate,
        triage_annotate=triage,
        compare=compare,
        limit=int(limit) if limit is not None else None,
        since=since,
        until=until,
        resume=resume,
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


@task(name="register-jump-triage")
def register_jump_triage(c, out=None):
    """Render worst-10% / next-10% / best-50% registration-jump pairs for review.

    Prior frame in red, the jump-side current frame in green, summed into one
    composite -- aligned content reads yellow, misaligned content separates
    into red/green fringing. Writes
    output/register_jump_triage/{band}/{product_id}.png plus an index.csv.
    Browse the three directories to find where a real jump starts looking
    like a jump (`KI-32`) -- that's the whole point of the percentile split
    rather than a fixed px cutoff.

    Depends on `register_jump` (and, transitively, everything it depends on).
    Writes nothing back to the database.
    """
    from pathlib import Path

    from voyager_flyby import config, jump_triage

    _run_stage("register_jump")
    out_dir = Path(out) if out else config.REPO_ROOT / "output/register_jump_triage"
    counts = jump_triage.run(_connect(), out_dir)
    total = sum(counts.values())
    print(f"\n[jump_triage] {total} frames -> {out_dir}")
    for band, n in sorted(counts.items()):
        print(f"  {band:<12} {n:>4}")


@task(name="attribution-eval")
def attribution_eval(c, out=None, n=None):
    """Render a by-eye sample of `register_jump.attribution`'s classification.

    Four buckets, each the worst `n` frames of its kind (default
    `config.ATTRIBUTION_EVAL_SAMPLE_N`): `fail_correlator`, `fail_anchor`,
    `fail_both` (the three `attribution` values, renamed so the directory
    reads as a failure sample), plus `good` -- the `n` *least* jumpy ranked
    frames, as a control group. Same red/green overlay render as
    `register-jump-triage`, just bucketed by attribution instead of
    percentile. Writes output/attribution_evaluation/{bucket}/{product_id}.png
    plus an index.csv.

    Depends on `register_jump` (and, transitively, everything it depends on).
    Writes nothing back to the database.
    """
    from pathlib import Path

    from voyager_flyby import config, jump_triage

    _run_stage("register_jump")
    out_dir = Path(out) if out else config.REPO_ROOT / "output/attribution_evaluation"
    conn = _connect()
    cands = jump_triage.attribution_candidates(conn, n=int(n) if n is not None else None)
    counts = jump_triage.run(conn, out_dir, cands=cands)
    total = sum(counts.values())
    print(f"\n[attribution_eval] {total} frames -> {out_dir}")
    for band, cnt in sorted(counts.items()):
        print(f"  {band:<16} {cnt:>4}")


@task(name="annotate-jumps")
def annotate_jumps(c, port=None):
    """Launch the browser-based jump-correction annotation tool.

    Ensures register_jump is current (cheap, no image I/O), then serves the
    tool at http://127.0.0.1:<port>/ until Ctrl-C. Open a browser to it
    yourself; this task does not launch one. Saves land in `register_override`
    (not derived, so `inv reset-derived` never touches it -- see KNOWN_ISSUES
    KI-44 for why that table has no checked-in backup yet).
    """
    from voyager_flyby import config
    from voyager_flyby.annotate_server import create_app

    _run_stage("register_jump")
    app = create_app(_connect)
    app.run(port=port or config.REGISTER_ANNOTATE_PORT, debug=False)


@task(name="export-overrides")
def export_overrides(c, path=None):
    """Dump `register_override` (hand corrections) to data/inputs/register_overrides.json.

    The checked-in backup for KI-44. Commit the file; restore with
    `inv import-overrides`.
    """
    from pathlib import Path

    from voyager_flyby import annotate, config

    path = Path(path) if path else config.REPO_ROOT / "data" / "inputs" / "register_overrides.json"
    conn = _connect()
    n = annotate.export_overrides(conn, path)
    print(f"[export-overrides] {n} override(s) -> {path}")


@task(name="import-overrides")
def import_overrides(c, path=None):
    """Upsert hand corrections from data/inputs/register_overrides.json into the DB."""
    from pathlib import Path

    from voyager_flyby import annotate, config

    path = Path(path) if path else config.REPO_ROOT / "data" / "inputs" / "register_overrides.json"
    conn = _connect()
    n = annotate.import_overrides(conn, path)
    print(f"[import-overrides] {n} override(s) <- {path}")


@task(name="dwell-options")
def dwell_options(c, out=None):
    """Render every dwell-flagged frame for curation, selected or not.

    Writes output/dwell-options/{selected,unselected}/{product_id}.png using the
    same five-stretch sheet as the triage, so a frame can be judged the same way
    wherever it turns up. Selection comes from data/inputs/dwell_sequence.json.
    """
    from pathlib import Path

    from voyager_flyby import config, dwell, triage

    _run_stage("ingest")
    out_dir = Path(out) if out else config.REPO_ROOT / "output/dwell-options"
    chosen = {e.product_id for e in dwell.load_sequence()}
    pids = triage.dwell_ids()
    counts = triage.run(
        _connect(),
        out_dir,
        product_ids=pids,
        grouper=lambda pid, _s: "selected" if pid in chosen else "unselected",
    )
    print(f"\n[dwell-options] {sum(counts.values())} frames -> {out_dir}")
    for k, n in sorted(counts.items()):
        print(f"  {k:<12} {n:>4}")


@task(name="band-review", iterable=["product"])
def band_review(c, out=None, product=None, no_band_limit=600, all_frames=False):
    """Classify every used frame for horizontal dropout bands and render both classes.

    Writes output/horizontal_band/{has_band,no_band}/. Filenames lead with the
    measured height and depth so the directory sorts worst-first, and the
    detected rows are outlined on the frame, so a misclassification reads as a
    misclassification rather than as a frame that merely looks odd.

    The negative class is capped at --no-band-limit (default 600) because it is
    most of the dataset; the cap keeps every near-miss first and fills the rest
    with a random sample of clean frames. --all-frames renders all of them.

    Depends on ingest only: the bands are in the source pixels, and nothing
    downstream of ingest changes them.
    """
    from pathlib import Path

    from voyager_flyby import bands, config

    _run_stage("ingest")
    out_dir = Path(out) if out else config.REPO_ROOT / "output/horizontal_band"
    conn = _connect()
    if product:
        pids = list(product)
    else:
        pids = [
            r[0]
            for r in conn.execute(
                "SELECT product_id FROM image_metadata WHERE is_used = 1 ORDER BY product_id"
            )
        ]
    meta = {
        r["product_id"]: dict(r)
        for r in conn.execute(
            "SELECT product_id, image_time, filter_name, exposure_duration FROM image_metadata"
        )
    }
    counts = bands.review(
        pids,
        out_dir,
        meta=meta,
        no_band_limit=None if all_frames else no_band_limit,
    )
    scanned = counts.pop("scanned")
    print(f"\n[band-review] scanned {scanned} frames -> {out_dir}")
    print(f"  has_band   {counts['has_band']:>5}   ({100 * counts['has_band'] / scanned:.1f}%)")
    print(f"  no_band    {counts['no_band']:>5}   rendered, of {scanned - counts['has_band']}")
    print(f"  near_miss  {counts['near_miss']:>5}   inside no_band: measured, under threshold")


@task(name="dwell-window-review")
def dwell_window_review(c, out=None):
    """Render the frames the dwell section cuts out, so they can be reviewed.

    These are the frames actually at closest approach. None of them has been
    hand-reviewed -- the triage set was the bad list -- so every dwell candidate
    so far comes from outside the window. Writes output/dwell-window-review/
    on the same five-stretch sheet as the triage.
    """
    from pathlib import Path

    from voyager_flyby import config, triage

    _run_stage("ingest")
    out_dir = Path(out) if out else config.REPO_ROOT / "output/dwell-window-review"
    conn = _connect()
    pids = triage.dwell_window_ids(conn)
    counts = triage.run(conn, out_dir, product_ids=pids)
    print(f"\n[dwell-window-review] {sum(counts.values())} frames -> {out_dir}")
    for k, n in sorted(counts.items(), key=lambda kv: -kv[1]):
        print(f"  {k:<12} {n:>4}   {triage.CLASS_NOTES[k]}")


@task
def excluded(c, out=None):
    """Render every frame the hand review rejected, so the rejection can be checked.

    Same five-stretch sheet as the triage, grouped by the measured class, into
    output/excluded/. This is the audit trail for what the film leaves out on
    quality grounds -- it does not cover frames dropped by the camera-by-date
    rule or by EXPORT_EXCLUDED_FILTERS, which are selection, not quality.
    """
    from pathlib import Path

    from voyager_flyby import config, triage

    _run_stage("ingest")
    out_dir = Path(out) if out else config.REPO_ROOT / "output/excluded"
    counts = triage.run(_connect(), out_dir, product_ids=triage.excluded_ids())
    print(f"\n[excluded] {sum(counts.values())} frames -> {out_dir}")
    for k, n in sorted(counts.items(), key=lambda kv: -kv[1]):
        print(f"  {k:<12} {n:>4}   {triage.CLASS_NOTES[k]}")


@task(name="filter-compare")
def filter_compare(c, out=None, step_hours=None, pane_px=None, limit=None):
    """Six-pane, time-aligned video comparing filter brightness (turn 24).

    One grid frame per mission instant (coarse, whole-mission spread by
    default), each pane the nearest is_used frame of that filter, placed and
    stretched exactly as saturn_stabilized renders today. Diagnostic only --
    writes output/filter_compare/{images,video.mp4}, no DB writes, no
    pipeline integration. --limit renders only the first N instants, for a
    quick look before committing to a full run.

    Depends on normalize (histogram_norm) and saturn_centered_scaled
    (placement); both are forced to run. register is used opportunistically
    if its table already exists, but is not forced -- most candidate frames
    for this tool fall outside export.select_frames's set, which is the only
    set register covers (DRIFT.md finding 2).
    """
    from pathlib import Path

    from voyager_flyby import config
    from voyager_flyby import filter_compare as fc

    _run_stage("normalize")
    _run_stage("saturn_centered_scaled")
    out_dir = Path(out) if out else config.REPO_ROOT / "output/filter_compare"
    fc.run(
        _connect(),
        out_dir,
        step_hours=float(step_hours) if step_hours is not None else None,
        pane_px=int(pane_px) if pane_px is not None else None,
        limit=int(limit) if limit is not None else None,
    )


# --------------------------------------------------------------------------
# Experiments -- the analysis-by-synthesis direction (turns 25-29): a
# synthetic Saturn renderer, a parameter sweep over it, and a validation of
# register's translation recovery against it. Parked as of turn 29's build
# ("I don't think we're going to go down this road") -- not part of the
# pipeline (nothing here writes to the DB or feeds export/register/
# normalize), not under active development, but still runnable as-is. Code
# lives in voyager_flyby.experiments; see SPEC.md/KNOWN_ISSUES.md for what
# was found before this was set aside.
# --------------------------------------------------------------------------


@task(name="synth-compare")
def synth_compare(c, out=None, pane_px=None, limit=None, step=None):
    """Real frame | synthetic SPICE-only render, side by side (turn 25).

    Whole mission, the real film's own frame list and cadence
    (export.select_frames()'s ordering/filtering, reused read-only). Both
    panes are placed at SPICE's raw, uncorrected prediction (zoom 1, no
    rotation) -- not saturn_centered_scaled/register's corrected placement.
    Diagnostic only -- writes output/synth_compare/{images,video.mp4}, no
    DB writes, no pipeline integration. --limit renders only the first N
    frames; --step N renders every Nth frame instead of every one, as an
    escape hatch if a --limit smoke test shows full cadence is too slow --
    default is every frame, matching the real film.

    Depends on spice (spice_geometry) and normalize (p01/p99 for the real
    pane); both are forced to run. register is not used at all -- both
    panes are deliberately placed at SPICE's raw prediction, not register's
    corrected one.
    """
    from pathlib import Path

    from voyager_flyby import config
    from voyager_flyby.experiments import synth_render

    _run_stage("spice")
    _run_stage("normalize")
    out_dir = Path(out) if out else config.REPO_ROOT / "output/synth_compare"
    synth_render.run(
        _connect(),
        out_dir,
        pane_px=int(pane_px) if pane_px is not None else None,
        limit=int(limit) if limit is not None else None,
        step=int(step) if step is not None else None,
    )


@task(name="synth-sweep")
def synth_sweep(c, out=None, pane_px=None):
    """A parameter-space family of synthetic Saturn images (turn 27).

    5,184 images across seven camera/sun pose parameters (distance,
    inclination, azimuth, roll, pointing offset row/col, sun elevation) --
    no real mission frame, no database, no pipeline dependency at all.
    Writes output/synthetic_configurations/{images,manifest.csv}.
    """
    from pathlib import Path

    from voyager_flyby import config
    from voyager_flyby.experiments import synth_sweep as sweep

    out_dir = Path(out) if out else config.REPO_ROOT / "output/synthetic_configurations"
    sweep.run(out_dir, pane_px=int(pane_px) if pane_px is not None else None)


@task(name="synth-translation-detect")
def synth_translation_detect(c, out=None, pane_px=None):
    """Validate register.select_shift's translation recovery against known
    ground truth, across turn 27's whole 5,184-configuration grid (turn 29).

    No real frame, no database. Writes
    output/synth_translation_detect/{images,results.csv,summary.txt}.
    """
    from pathlib import Path

    from voyager_flyby import config
    from voyager_flyby.experiments import synth_translation_detect as detect

    out_dir = Path(out) if out else config.REPO_ROOT / "output/synth_translation_detect"
    detect.run(out_dir, pane_px=int(pane_px) if pane_px is not None else None)


@task(name="synth-translation-detect-reroll")
def synth_translation_detect_reroll(c, out=None, pane_px=None):
    """Re-render synth-translation-detect's annotated images from an
    existing run's results.csv, without re-running detection (turn 29
    follow-up): left pane is the original render, right pane is the true
    frame corrected by the *detected* shift, so a correct detection makes
    the two panes line up and any visible offset is the residual error.
    Writes output/synth_translation_detect/images_corrected/.
    """
    from pathlib import Path

    from voyager_flyby import config
    from voyager_flyby.experiments import synth_translation_detect as detect

    out_dir = Path(out) if out else config.REPO_ROOT / "output/synth_translation_detect"
    detect.reroll_corrected(out_dir, pane_px=int(pane_px) if pane_px is not None else None)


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
        "register": used,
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


@task(name="notebook-centering")
def notebook_centering(c):
    """Launch the CoG-vs-frame-centre centering diagnostics notebook."""
    _notebook(c, "centering")
