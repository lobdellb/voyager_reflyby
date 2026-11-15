"""Invoke task runner (replaces Makefiles).

Stage tasks declare and run their dependencies via the pipeline dependency
graph (pipeline.run_with_deps): running `inv normalize` first runs ingest and
qc, each a cheap no-op when already complete. Since turn 35 that path also
auto-dirties on a config change or a stale consumed-input stamp, and will not
start an expensive stage with pending work without --yes (`pipeline.run_stages`);
there is no other way to run a stage. Notebook tasks only launch the
notebook; they do not force a (possibly hours-long) pipeline run first — run
the stage task yourself if its data is missing.
"""

from invoke import task


def _connect(db_path=None):
    """The cache DB, or another database file (`--db PATH`) where a task offers it."""
    from voyager_flyby import db

    return db.connect(db_path)


def _gated(fn) -> None:
    """Run `fn()`, turning the pipeline's expensive-stage gate into a clean
    non-zero exit (no traceback) that says why and how to proceed."""
    from invoke import Exit

    from voyager_flyby import pipeline

    try:
        fn()
    except pipeline.NeedsConfirmation as e:
        raise Exit(f"[pipeline] not started:\n{e}", code=1) from None


def _run_stage(name: str, yes: bool = False, db_path=None) -> None:
    """`pipeline.run_with_deps` for one stage: config auto-dirty, stamp
    dirtying, then the expensive gate (`--yes` to pass it)."""
    from voyager_flyby import pipeline

    conn = _connect(db_path)
    _gated(lambda: pipeline.run_with_deps(conn, name, yes=yes))


# Every stage task takes --yes (start an expensive stage that has pending
# work; without it the task explains what is pending and exits non-zero) and
# --db PATH (run against another database, e.g. a scratch copy). Before any
# stage runs, a config change since a stage last recorded its fingerprint
# dirties it (with cascade), and rows whose consumed-input stamps no longer
# match their upstream are dirtied (turn 35).


@task
def ingest(c, yes=False, db=None):
    """Run the ingest stage (PDS archives -> image_metadata + pickles). Expensive."""
    _run_stage("ingest", yes, db)


@task
def qc(c, yes=False, db=None):
    """Run QC (sets is_hand_flagged_bad / is_saturn_target / is_used)."""
    _run_stage("qc", yes, db)


@task
def opus(c, yes=False, db=None):
    """Run OPUS geometry fetch + parse-and-load. Expensive (network)."""
    _run_stage("opus", yes, db)


@task
def horizons(c, yes=False, db=None):
    """Run Horizons state fetch + parse-and-load. Expensive (network)."""
    _run_stage("horizons", yes, db)


@task
def normalize(c, yes=False, db=None):
    """Run the low-fi histogram normalizer. Expensive."""
    _run_stage("normalize", yes, db)


@task
def cog(c, yes=False, db=None):
    """Run the center-of-gravity stage. Expensive."""
    _run_stage("cog", yes, db)


@task
def spice(c, yes=False, db=None):
    """Run the SPICE geometry stage (kernel capture + per-image geometry)."""
    _run_stage("spice", yes, db)


@task(name="saturn-centered-scaled")
def saturn_centered_scaled(c, yes=False, db=None):
    """Run the scale-continuity stage (per-frame zoom + paste offset). Expensive."""
    _run_stage("saturn_centered_scaled", yes, db)


@task
def register(c, yes=False, db=None):
    """Run frame-to-frame registration (residual pointing correction). Expensive (~46 min).

    Resumes from the first film frame without a pipeline_state row and
    recomputes from there to the end (the chain carries state forward).
    """
    _run_stage("register", yes, db)


@task(name="register-jump")
def register_jump(c, yes=False, db=None):
    """Run the register-jump stage (persists e/delta_e/attribution per frame).

    Pure arithmetic over register/saturn_centered_scaled/image_cog -- no image
    loads, seconds for the whole archive. Feeds `inv register-jump-triage`.
    Runs `register` first, so it is gated behind `--yes` while `register` has
    pending work.
    """
    _run_stage("register_jump", yes, db)


@task(name="orb-features")
def orb_features(c, yes=False, db=None):
    """ORB keypoints for every film frame, blurred view (turn 40). Expensive (~10 min)."""
    _run_stage("orb_features", yes, db)


@task(name="orb-blemishes")
def orb_blemishes(c, yes=False, db=None):
    """The per-camera blemish map and each frame's surviving keypoints (seconds)."""
    _run_stage("orb_blemishes", yes, db)


@task(name="orb-matches")
def orb_matches(c, yes=False, db=None):
    """Every film frame matched against the 1-8, 10, 13 and 16 later. Expensive (~80 min)."""
    _run_stage("orb_matches", yes, db)


@task(name="rotation-fix")
def rotation_fix(c, yes=False, db=None):
    """Measure and correct episodes of wrong scheduled rotation, gated on the ring axis."""
    _run_stage("rotation_fix", yes, db)


@task(name="orb-links")
def orb_links(c, yes=False, db=None):
    """One shift per pair 1, 2, 3, 5 and 8 apart, under the corrected rotation (minutes)."""
    _run_stage("orb_links", yes, db)


@task(name="orb-solve")
def orb_solve(c, yes=False, db=None):
    """The film's positions from the ORB links and the hand pins (seconds), plus the
    pinning review. Re-run after saving pins: `inv export` refuses until it has."""
    _run_stage("orb_solve", yes, db)


@task(name="orb-review")
def orb_review(c, kind="all", out=None, db=None):
    """List the frames worth a hand pin, from the last `inv orb-solve`.

    Kinds: pin_conflict (a pin its links disagree with), no_links, loose_group
    (one suggested frame per group not joined to the rest), few_links. Prints a
    count per kind and writes the list (film order) to --out, default
    scratch/orb_review.txt. Read-only.
    """
    from pathlib import Path

    from voyager_flyby import annotate, config

    conn = _connect_readonly(db or config.DB_PATH)
    rows = annotate.review_group(conn, kind)
    if not rows:
        print("[orb-review] nothing listed (has `inv orb-solve` run?)")
        return
    path = Path(out) if out else config.REPO_ROOT / "scratch" / "orb_review.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    times = dict(conn.execute("SELECT product_id, image_time FROM image_metadata"))
    with path.open("w") as f:
        f.write("frame\tproduct_id\timage_time\tgood_links\tkind\tpinned\tnote\n")
        for r in rows:
            f.write(
                f"{r['frame_number']}\t{r['product_id']}\t{times.get(r['product_id'])}\t"
                f"{r['good_links']}\t{r['review_kind']}\t{int(r['has_override'])}\t"
                f"{r['review_note']}\n"
            )
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["review_kind"]] = counts.get(r["review_kind"], 0) + 1
    for k, v in counts.items():
        print(f"[orb-review] {k}: {v}")
    print(f"[orb-review] {len(rows)} frame(s) -> {path}")


@task(name="vacuum-db")
def vacuum_db(c, yes=False):
    """Give the database file back the space dropped tables left (SQLite VACUUM).

    Needs as much free disk again as the database while it runs. Prints the
    sizes; does nothing without --yes.
    """
    import sqlite3

    from voyager_flyby import config

    size = config.DB_PATH.stat().st_size
    conn = sqlite3.connect(config.DB_PATH)
    free = conn.execute("PRAGMA freelist_count").fetchone()[0]
    page = conn.execute("PRAGMA page_size").fetchone()[0]
    print(f"[vacuum-db] {size / 1e9:.2f} GB, of which {free * page / 1e9:.2f} GB is free pages")
    if not yes:
        print("[vacuum-db] nothing done; re-run with --yes")
        return
    conn.execute("VACUUM")
    conn.close()
    print(f"[vacuum-db] now {config.DB_PATH.stat().st_size / 1e9:.2f} GB")


@task(name="run-all")
def run_all(c, yes=False, db=None):
    """Run every stage in dependency order (ingest through register_jump).

    Each stage runs exactly ONCE. Calling run_with_deps per stage instead would
    re-run every upstream stage for each downstream one -- ingest seven times over
    -- and a completed stage is only *nearly* free: ingest still re-verifies every
    archive against the database, which is minutes of work to conclude there is
    nothing to do.

    Goes through the same config auto-dirty, stamp dirtying and expensive gate
    as every stage task (`pipeline.run_all`): without --yes it starts nothing
    while any expensive stage has pending work, and names them all.
    """
    from voyager_flyby import pipeline

    conn = _connect(db)
    _gated(lambda: pipeline.run_all(conn, yes=yes))


@task(name="backfill-register-state")
def backfill_register_state(c, db=None):
    """One-off (turn 35): give `register` the pipeline_state rows it never kept.

    Inserts a completion row for every `register` row with a status (they were
    computed; whether they are still valid is the consumed-input stamps' job,
    and `inv status` will report them stale on a database with `KI-45`), and
    deletes the dead `limb_fit` stage's rows. Idempotent; runs no stage.
    --db PATH works on another database (try a scratch copy first).
    """
    from voyager_flyby import config
    from voyager_flyby.stages.register import backfill_state

    path = db or config.DB_PATH
    report = backfill_state(_connect(path))
    print(
        f"[backfill-register-state] {path}: {report['register_rows_inserted']} register "
        f"completion row(s) inserted, {report['limb_fit_rows_deleted']} limb_fit row(s) deleted"
    )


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
    "orb_features": "orb_features",
    "orb_blemishes": "orb_blemishes",
    "orb_matches": "orb_matches",
    "rotation_fix": "rotation_fix",
    "orb_links": "orb_links",
    "orb_solve": "orb_solve",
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
    allow_stale=False,
    db=None,
    overlay=True,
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

    Also writes overlay/overlay_NNNNN.jpg for every film frame after the first,
    numbered like its image_NNNNN.png: the frame before in red and this one in
    green, placed as in the video, for leafing through to find a failed
    registration (yellow where they agree). --no-overlay skips them (~4 GB).

    Refuses stale or incomplete inputs (turn 35): a config change since a
    consumed stage was computed, stale consumed-input stamps, pending work, or
    a frame missing a base/register row -- it prints the list and exits
    non-zero before writing anything. --allow-stale renders anyway, writing
    the list to stale.txt in the run directory and burning
    "STALE INPUTS: see stale.txt" into every frame (annotation forced on).
    Every run writes override_review.txt (hand overrides whose rotation/scale
    delta now sits on a changed base; empty when none). Runs no stage and
    dirties nothing. --db PATH reads another database (e.g. a scratch copy).
    """
    from invoke import Exit

    from voyager_flyby.export import StaleInputs, run_export

    try:
        run_export(
            name,
            annotate=annotate,
            triage_annotate=triage,
            compare=compare,
            limit=int(limit) if limit is not None else None,
            since=since,
            until=until,
            resume=resume,
            conn=_connect(db) if db else None,
            allow_stale=allow_stale,
            overlay=overlay,
        )
    except StaleInputs as e:
        raise Exit(f"[export] refused: {e}", code=1) from None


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

    Depends on `register_jump` (and, transitively, everything it depends on),
    brought up to date through the pipeline gate first -- so while `register`
    is stale this exits until `inv register --yes` has run. There is
    no --allow-stale (`KI-53`). Frames are placed from `FrameSequence` rows
    composed `upto="register"` (no hand override). Writes nothing back to the
    database.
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

    Depends on `register_jump` (and, transitively, everything it depends on),
    brought up to date through the pipeline gate first -- so while `register`
    is stale this exits until `inv register --yes` has run. There is
    no --allow-stale (`KI-53`). Writes nothing back to the database.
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
def annotate_jumps(c, port=None, allow_stale=False):
    """Launch the browser-based pin annotation tool.

    Ensures `orb_solve` is current (seconds once the ORB stages have run), then
    serves the tool at http://127.0.0.1:<port>/ until Ctrl-C. Open a browser to
    it yourself; this task does not launch one. Its frame list is the ORB
    solve's pinning review (turn 40). Saves land in `register_override` (not
    derived, so `inv reset-derived` never touches it; its checked-in backup is
    `inv export-overrides`, KI-44). After saving, `inv orb-solve` re-solves and
    refreshes the review; the tool does not re-solve by itself. "mark bad & next"
    (key b) records a frame in data/inputs/marked_bad.json, which qc reads:
    `inv mark-dirty qc` then `inv orb-solve --yes` takes marked frames out of
    the film (KI-67).

    "Current" goes through the pipeline gate: while an expensive ORB stage is
    pending, this exits until it has run with --yes. --allow-stale skips that
    gate (no stage runs, nothing is dirtied) and serves the tool over whatever
    orb_solve holds, with a warning.

    Saves are stored as pins (absolute source-px centres) with the geometry
    they were authored against; the tool itself still edits deltas. Always
    serves the real cache DB: there is no --db (`KI-53`).
    """
    from voyager_flyby import config
    from voyager_flyby.annotate_server import create_app

    if allow_stale:
        print(
            "[annotate-jumps] WARNING: --allow-stale: orb_solve was NOT brought up to "
            "date; the review and geometry shown may be computed from stale inputs "
            "(see `inv status`)."
        )
    else:
        _run_stage("orb_solve")
    app = create_app(_connect)
    app.run(port=port or config.REGISTER_ANNOTATE_PORT, debug=False)


@task(name="export-overrides")
def export_overrides(c, path=None, db=None):
    """Dump `register_override` (hand corrections) to data/inputs/register_overrides.json.

    The checked-in backup for KI-44, in format 2: each override's pin
    (absolute source-px centre), rotation/scale deltas and authored-against
    stamps, plus a read-only `context` block. Commit the file; restore with
    `inv import-overrides`. --path writes elsewhere; --db PATH reads another
    database (e.g. a scratch copy). Refuses a table still in the
    pre-turn-35 delta form: run `inv migrate-overrides` first.
    """
    from pathlib import Path

    from voyager_flyby import annotate, config

    path = Path(path) if path else config.REPO_ROOT / "data" / "inputs" / "register_overrides.json"
    conn = _connect(db)
    n = annotate.export_overrides(conn, path)
    print(f"[export-overrides] {n} override(s) -> {path}")


@task(name="import-overrides")
def import_overrides(c, path=None, db=None):
    """Upsert hand corrections from data/inputs/register_overrides.json into the DB.

    Accepts format 2 (pins) directly, and format 1 (the pre-turn-35 delta
    form) by converting each delta to a pin with that file's own `context`.
    All or nothing. --path reads another file; --db PATH writes another
    database (e.g. a scratch copy).
    """
    from pathlib import Path

    from voyager_flyby import annotate, config

    path = Path(path) if path else config.REPO_ROOT / "data" / "inputs" / "register_overrides.json"
    conn = _connect(db)
    n = annotate.import_overrides(conn, path)
    print(f"[import-overrides] {n} override(s) <- {path}")


@task(name="migrate-overrides")
def migrate_overrides(c, db=None):
    """One-off (turn 35): convert `register_override` from deltas to pins.

    Each override's pin is the frame's composed final centre computed before
    the migration, its stamps the frame's current base and `register` values.
    One transaction: the new table is verified against the pre-migration
    geometry (row count, every pin, every film frame's final transform, to
    1e-9) before the old one is dropped, and re-verified through the real
    reader after the swap; any failure rolls back and leaves the old table
    untouched. Idempotent: a table already in pin form is reported and left
    alone. Runs no stage. --db PATH migrates another database (try a scratch
    copy first). Take `inv export-overrides` before, and again after (v2).
    """
    from voyager_flyby import annotate, config

    path = db or config.DB_PATH
    conn = _connect(path)
    report = annotate.migrate_overrides_to_pins(conn)
    if report["status"] == "already":
        print(
            f"[migrate-overrides] {path}: already in pin form "
            f"({report['rows']} rows); nothing to do"
        )
    elif report["status"] == "absent":
        print(f"[migrate-overrides] {path}: no register_override table; nothing to do")
    else:
        print(
            f"[migrate-overrides] {path}: {report['rows']} override(s) migrated to pins "
            f"({report['overrides_in_film']} in the film); verified "
            f"{report['film_frames_checked']} film frames: max pin change "
            f"{report['max_pin_change']:.3g}, max final-transform change "
            f"{report['max_film_change']:.3g}"
        )


def _connect_readonly(path):
    """A read-only connection (SQLite `mode=ro`), typed like `db.connect`'s.

    For tools that must never write: unlike `db.connect` it does not create the
    file, its directory or `pipeline_state`.
    """
    import sqlite3
    from pathlib import Path

    from voyager_flyby import db  # noqa: F401 -- importing it registers the TIMESTAMP converter

    path = Path(path).resolve()
    if not path.exists():
        raise SystemExit(f"no database at {path}")
    conn = sqlite3.connect(
        f"file:{path}?mode=ro",
        uri=True,
        detect_types=sqlite3.PARSE_DECLTYPES | sqlite3.PARSE_COLNAMES,
    )
    conn.row_factory = sqlite3.Row
    return conn


def _snapshot_path(tag_or_path: str):
    """`data/cache/golden/geometry_<tag>.json`, or the argument itself if it is a path."""
    from pathlib import Path

    from voyager_flyby import config

    if tag_or_path.endswith(".json") or "/" in tag_or_path:
        return Path(tag_or_path)
    return config.REPO_ROOT / "data" / "cache" / "golden" / f"geometry_{tag_or_path}.json"


@task(name="geometry-snapshot")
def geometry_snapshot(c, tag=None, db=None, force=False):
    """Write every film frame's per-layer geometry to data/cache/golden/geometry_<tag>.json.

    Layers: base (saturn_centered_scaled) -> after_register -> final (with the
    hand override), composed by `placement.FrameSequence` -- the turn-step
    check of brief §5.5: snapshot before and after a change, then
    `inv geometry-diff`. --db PATH reads another database (e.g. a scratch
    copy). Opens the database read-only and deliberately runs no stage first:
    a snapshot records what is there, and must never start `register`.
    Refuses to overwrite an existing snapshot unless --force, so a golden
    file cannot be clobbered by a mistyped tag.
    """
    import json

    from voyager_flyby import config, placement

    if not tag:
        raise SystemExit("geometry-snapshot needs --tag T")
    out = _snapshot_path(tag)
    if out.exists() and not force:
        raise SystemExit(f"{out} exists; pass --force to overwrite it")
    conn = _connect_readonly(db or config.DB_PATH)
    records = placement.snapshot(conn)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w") as f:
        json.dump(records, f)
    print(f"[geometry-snapshot] {len(records)} frames -> {out}")


@task(name="geometry-diff", positional=["a", "b"])
def geometry_diff(c, a, b, tol=1e-6, expect_none=False):
    """Compare two geometry snapshots (tags or .json paths), per layer and field.

    Reports frames only in one snapshot, frames whose relative order changed,
    and for base / after_register / final x zoom / rotation_deg / center_row /
    center_col how many frames moved by more than --tol (default 1e-6), with
    the largest changes. --expect-none exits non-zero on any difference: the
    form a plan's "expected diff: none" is checked in.
    """
    import json

    from invoke import Exit

    from voyager_flyby import placement

    path_a, path_b = _snapshot_path(a), _snapshot_path(b)
    with open(path_a) as f:
        snap_a = json.load(f)
    with open(path_b) as f:
        snap_b = json.load(f)
    report = placement.diff(snap_a, snap_b, tol=float(tol))
    print(placement.format_diff(report, a, b))
    if expect_none and placement.has_differences(report):
        raise Exit("[geometry-diff] differences found, and --expect-none was given", code=1)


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
    """Delete pipeline_state rows so work is redone (optionally one product / cascading).

    For what the automatic checks cannot see -- chiefly an edit to a data file
    a stage reads, e.g. `inv mark-dirty qc` after editing
    image_quality_labels.json (`KI-47`). Config edits, VERSION bumps and stale
    stamps dirty on their own at the next stage task.
    """
    from voyager_flyby import pipeline

    deleted = pipeline.mark_dirty(_connect(), stage, product_id=product, cascade=cascade)
    for name, count in deleted.items():
        print(f"marked dirty: {name} ({count} state rows deleted)")


@task
def status(c, db=None):
    """Per-stage done/pending counts, SPICE coverage, and a freshness report.

    Freshness (turn 35): per stage, a config change since its fingerprint was
    recorded, stale consumed-input stamps, and pending work; plus which stages
    have no config baseline yet, and the hand-override review count. Strictly
    read-only: the database is opened with SQLite `mode=ro`, so this can never
    dirty, record or create anything. --db PATH reads another database.
    """
    from voyager_flyby import config, pipeline
    from voyager_flyby import db as dbmod

    conn = _connect_readonly(db or config.DB_PATH)
    stages = pipeline.registry()
    tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}

    fresh = pipeline.freshness(conn, stages=stages)
    pending = {s.stage: set(s.product_ids) for s in fresh if s.kind == "pending"}
    print(f"{'stage':<24} {'done':>8} {'pending':>8}  expensive")
    for n, s in stages.items():
        done = len(dbmod.done_ids(conn, n)) if "pipeline_state" in tables else 0
        p = pending.get(n, set())
        shown = "all" if p == {pipeline.STAGE_SCOPED} else str(len(p))
        print(f"{n:<24} {done:>8} {shown:>8}  {'yes' if s.expensive else ''}")
    print(
        "\nnote: ingest 'pending' counts against products discovered so far; "
        "archives not yet scanned contribute nothing until read. register and "
        "register_jump count film frames."
    )
    if "spice_geometry" in tables:
        from voyager_flyby.stages.spice import coverage_summary

        print()
        print(coverage_summary(conn))

    print("\nfreshness (read-only; `inv <stage>` dirties and re-runs, `inv export` refuses):")
    for s in fresh:
        print(f"  {pipeline.format_stale(s)}")
    if not [s for s in fresh if s.kind != "pending"]:
        print("  no config or stamp mismatches")
    no_baseline = [n for n in stages if not dbmod.recorded_config(conn, n)]
    if no_baseline:
        print(
            f"  no config baseline yet (recorded the first time a stage task runs): "
            f"{', '.join(no_baseline)}"
        )
    try:
        from voyager_flyby.placement import FrameSequence

        review = FrameSequence.load(conn).override_review()
        print(f"  hand overrides listed for review: {len(review)}")
    except Exception as e:  # a status report must not die on a half-built database
        print(f"  hand overrides listed for review: unavailable ({e})")


def _orb_trial(c, upto: str, detector: str = "ORB", prep: str = "plain") -> None:
    """Run the off-to-the-side keypoint trial up to a step. Finished work is skipped."""
    c.run(
        f"ORB_TRIAL_DETECTOR={detector} ORB_TRIAL_PREP={prep} "
        f"uv run python -m orb_trial.run_all --upto {upto}",
        pty=True,
    )


@task(name="orb-trial-features")
def orb_trial_features(c):
    """ORB trial: find keypoints in every film frame."""
    _orb_trial(c, "features")


@task(name="orb-trial-blemishes")
def orb_trial_blemishes(c):
    """ORB trial: up to the map of source pixels where keypoints recur."""
    _orb_trial(c, "blemishes")


@task(name="orb-trial-links")
def orb_trial_links(c):
    """ORB trial: up to measuring a shift for each frame pair."""
    _orb_trial(c, "links")


@task(name="orb-trial-solve")
def orb_trial_solve(c):
    """ORB trial: up to the least-squares fit over all frames."""
    _orb_trial(c, "solve")


@task(name="orb-trial-evaluate")
def orb_trial_evaluate(c):
    """ORB trial: up to hold-out pins and the review queue."""
    _orb_trial(c, "evaluate")


@task(name="orb-trial-render")
def orb_trial_render(c):
    """ORB trial: up to side-by-side videos and frame-to-frame scores."""
    _orb_trial(c, "render")


@task(name="orb-trial-report")
def orb_trial_report(c):
    """ORB trial: everything, ending in report/summary.md, figures and contact sheets."""
    _orb_trial(c, "report")


@task(name="orb-trial")
def orb_trial(c):
    """Run the whole ORB trial (the same as orb-trial-report). Writes data/cache/orb_trial/."""
    _orb_trial(c, "report")


@task(name="sift-trial")
def sift_trial(c):
    """Run the whole trial with SIFT. Writes data/cache/sift_trial/."""
    _orb_trial(c, "report", detector="SIFT")


@task(name="orb-denoise-trial")
def orb_denoise_trial(c):
    """The whole ORB trial on denoised frames. Writes data/cache/orb_denoise_trial/."""
    _orb_trial(c, "report", prep="denoise")


@task(name="sift-trial-inspect")
def sift_trial_inspect(c, first, second):
    """Draw one SIFT link's matches and overlays: `inv sift-trial-inspect --first N --second M`."""
    c.run(
        "ORB_TRIAL_DETECTOR=SIFT uv run python -m orb_trial.inspect_pair "
        f"{int(first)} {int(second)}",
        pty=True,
    )


@task(pre=[orb_trial, sift_trial], name="compare-detectors")
def compare_detectors(c):
    """ORB against SIFT: data/cache/trial_comparison/comparison.md and a side-by-side video."""
    c.run("uv run python -m orb_trial.compare_detectors", pty=True)


def _frame_checks(c, module: str, args: str = "") -> None:
    """Run one step of the off-to-the-side frame checks. Writes data/cache/frame_checks/ only."""
    c.run(f"uv run python -m frame_checks.{module} {args}".strip(), pty=True)


@task(pre=[orb_trial], name="inlier-video")
def inlier_video(c):
    """ORB solve with pins, minimum inliers 8 vs 5, side by side in one video."""
    _frame_checks(c, "inlier_video")


@task(pre=[orb_trial], name="frame-checks-matches")
def frame_checks_matches(c):
    """Every frame against 11 neighbours: matches, the vote, and a rotation-free fit."""
    _frame_checks(c, "dense_matches")


@task(pre=[frame_checks_matches], name="rotation-check")
def rotation_check(c):
    """Measure scheduled-rotation errors, correct episodes, then write rotation/index.html."""
    _frame_checks(c, "rotation")
    _frame_checks(c, "rotation_review")


@task(pre=[rotation_check], name="miss-indicators")
def miss_indicators(c, min_inliers=8):
    """The five miss indicators per frame, plus errors planted on purpose to test them."""
    _frame_checks(c, "indicators", f"--min-inliers {int(min_inliers)}")
    _frame_checks(c, "planted", f"--min-inliers {int(min_inliers)}")


@task(pre=[miss_indicators], name="miss-gallery")
def miss_gallery(c, min_inliers=8):
    """Overlay stills of flagged and control frames: data/cache/frame_checks/gallery/index.html."""
    _frame_checks(c, "gallery", f"--min-inliers {int(min_inliers)}")
    _frame_checks(c, "report", f"--min-inliers {int(min_inliers)}")


@task(pre=[orb_trial, orb_denoise_trial], name="prep-video")
def prep_video(c):
    """The plain and denoised ORB solves with pins, side by side in one video."""
    _frame_checks(c, "prep_video")


@task(name="register-vs-orb-video")
def register_vs_orb_video(c, yes=False):
    """Off to the side (turn 40): the film as `register` placed it next to the film as
    the rotation fix and ORB solve place it now, at gamma 0.5, with how far apart the
    two are burned in. Writes data/cache/frame_checks/video/register_vs_orb.{mp4,csv,txt}.

    Brings `orb_solve` and `register` up to date first (both gated behind --yes).
    """
    _run_stage("orb_solve", yes)
    _run_stage("register", yes)
    _frame_checks(c, "register_vs_orb_video")


@task(pre=[orb_denoise_trial], name="miss-gallery-denoise")
def miss_gallery_denoise(c):
    """Dense matching, rotation, indicators and gallery on the denoised trial's links."""
    env = "ORB_TRIAL_PREP=denoise FRAME_CHECKS_ROOT=data/cache/frame_checks_denoise"
    for module in (
        "dense_matches",
        "rotation",
        "rotation_review",
        "indicators",
        "planted",
        "gallery",
        "report",
    ):
        c.run(f"{env} uv run python -m frame_checks.{module}", pty=True)


@task(name="frame-checks")
def frame_checks(c):
    """Everything in src/frame_checks, in order. Matching skips finished chunks."""
    c.run("uv run python -m frame_checks.run_all", pty=True)


@task(name="orb-trial-inspect")
def orb_trial_inspect(c, first, second):
    """ORB trial: draw one link's matches and overlays (--first FRAME --second FRAME)."""
    c.run(f"uv run python -m orb_trial.inspect_pair {int(first)} {int(second)}", pty=True)


def _notebook(c, stage: str) -> None:
    c.run(f"uv run marimo edit src/analysis/notebook_{stage}.py", pty=True)


@task(name="notebook-ingest")
def notebook_ingest(c):
    """Launch the ingest diagnostics notebook."""
    _notebook(c, "ingest")


@task(name="notebook-sift-trial")
def notebook_sift_trial(c):
    """Launch the trial's diagnostics notebook on the SIFT results."""
    c.run("ORB_TRIAL_DETECTOR=SIFT uv run marimo edit src/analysis/notebook_orb_trial.py", pty=True)


@task(name="notebook-orb-trial")
def notebook_orb_trial(c):
    """Launch the ORB trial diagnostics notebook."""
    _notebook(c, "orb_trial")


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
