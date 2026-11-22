"""Bucketed red/green overlay render: browse to find where a jump becomes real.

For every frame `register_jump` ranks, render the prior frame (red channel)
and the current, jump-side frame (green channel) summed into one composite,
placed exactly as `export` would place them (`export.place_on_canvas`, not
reimplemented -- a diagnostic that reinvents rendering can drift from what is
actually shown, the `KI-10` lesson). Aligned content reads yellow;
misaligned content separates into red/green fringing.

Banded by **percentile** of `delta_e`, not a fixed px cutoff
(`turns/30/brief.md` §1): worst 10%, 10th-20th percentile, and the best
half -- a sorting *sanity check* (does the worst decile actually look like
real jumps? does the best half actually look stable?), not an exhaustive
review. The middle band is deliberately left unrendered.

Nothing here writes to the database. Same discipline as `triage.run`:
images and an `index.csv` for a person to look at.
"""

from __future__ import annotations

import csv
import pickle
import sqlite3
from pathlib import Path

import numpy as np
from PIL import Image

from voyager_flyby import config, export
from voyager_flyby.placement import FrameSequence
from voyager_flyby.stages.ingest import pickle_path

INDEX_COLUMNS = (
    "product_id",
    "prior_product_id",
    "frame_number",
    "band",
    "rank0",
    "e",
    "delta_e",
    "shift_px",
    "dtarget_px",
    "attribution",
    "agreement",
    "candidate_rank",
    "status",
)


def band_for_rank(rank0: int, n: int) -> str | None:
    """Which review band a 0-indexed rank (over `delta_e` descending) falls
    into, or `None` for the deliberately-unrendered middle.

    Boundaries are **counts**, not a percentile *value* -- a value-based cut
    is ambiguous at ties and off-by-one prone; a count-based one gives exactly
    `round(n * FRAC)` frames in each band, always.
    """
    worst_n = round(n * config.REGISTER_JUMP_WORST_FRAC)
    next_n = round(n * config.REGISTER_JUMP_NEXT_FRAC)
    best_n = round(n * config.REGISTER_JUMP_BEST_FRAC)
    if rank0 < worst_n:
        return "worst_10pct"
    if rank0 < worst_n + next_n:
        return "next_10pct"
    if rank0 >= n - best_n:
        return "best_50pct"
    return None


def ranked_jumps(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Every frame with a measured jump, worst `delta_e` first -- `register_jump`
    joined back onto `register` for `agreement`/`candidate_rank`/`status`, which
    `register_jump` does not duplicate. Chain seeds (`delta_e IS NULL`) excluded.

    The full list, unbanded -- shared by `candidates` (which bands it) and the
    annotation tool's `annotate.ranked_group` (which slices it by percentile),
    so there is one join/order, not two that can drift (`KI-33`).
    """
    return conn.execute(
        "SELECT rj.*, r.agreement, r.candidate_rank, r.status "
        "FROM register_jump rj JOIN register r USING (product_id) "
        "WHERE rj.delta_e IS NOT NULL "
        "ORDER BY rj.delta_e DESC"
    ).fetchall()


def candidates(conn: sqlite3.Connection) -> list[dict]:
    """Every ranked frame, banded, worst first -- see `ranked_jumps`."""
    ranked = ranked_jumps(conn)
    n = len(ranked)
    out = []
    for rank0, r in enumerate(ranked):
        band = band_for_rank(rank0, n)
        if band is not None:
            out.append({"rank0": rank0, "band": band, **dict(r)})
    return out


def canvas_u8(image: np.ndarray, row: sqlite3.Row) -> np.ndarray:
    """One frame, placed and rescaled exactly as `export` renders it.

    Public (not `_`-prefixed) so tests can check the composite's channels
    against this directly, without going through pickled files on disk.
    """
    p01, p99 = row["p01"], row["p99"]
    canvas = export.place_on_canvas(
        image,
        row["zoom"] or 1.0,
        row["rotation_deg"] or 0.0,
        row["center_row"],
        row["center_col"],
        canvas=config.EXPORT_CANVAS_SIZE,
        fill=p01,
    )
    return export.rescale(canvas, p01, p99)


def _fmt(x) -> str:
    return "n/a" if x is None else f"{x:.0f}"


def render_pair(
    prior_row: sqlite3.Row,
    current_row: sqlite3.Row,
    images_dir: Path,
    caption_lines: list[str],
) -> Image.Image:
    """Prior frame in red, current (jump-side) frame in green, summed.

    Both rows must come from `placement.FrameSequence(source="register")`, composed
    `upto="position"` -- they carry the register-corrected
    `center_row`/`center_col`, `zoom`, `rotation_deg` and the `p01`/`p99` that
    `export` uses, so this is the frame as it would appear in the film before
    any hand override, not the raw source.
    """
    with open(pickle_path(images_dir, prior_row["product_id"]), "rb") as f:
        prior_image = pickle.load(f)
    with open(pickle_path(images_dir, current_row["product_id"]), "rb") as f:
        current_image = pickle.load(f)

    r = canvas_u8(prior_image, prior_row)
    g = canvas_u8(current_image, current_row)
    composite = np.stack([r, g, np.zeros_like(r)], axis=-1)
    img = Image.fromarray(composite, mode="RGB")

    font = export._load_font(config.TRIAGE_ANNOTATE_FONT_SIZE)
    export._annotate(img, font, caption_lines, bg_color=config.TRIAGE_ANNOTATE_BG_COLOR)
    return img


def attribution_candidates(conn: sqlite3.Connection, n: int | None = None) -> list[dict]:
    """A by-eye check of whether `register_jump.attribution` is actually
    classifying correctly (turn 32) -- not a percentile band (`candidates`'s
    job): the worst `n` frames in each of the three failure classes, plus
    the `n` *least* jumpy ranked frames as a "nothing's wrong here" control
    group. 'correlator'/'anchor'/'both' are renamed to 'fail_correlator'/
    'fail_anchor'/'fail_both' so the output directories read as failure
    samples, not the raw attribution value.
    """
    n = n if n is not None else config.ATTRIBUTION_EVAL_SAMPLE_N
    indexed = list(enumerate(ranked_jumps(conn)))  # (rank0, row), worst delta_e first

    out: list[dict] = []
    for raw, label in (
        ("correlator", "fail_correlator"),
        ("anchor", "fail_anchor"),
        ("both", "fail_both"),
    ):
        matches = [(rank0, r) for rank0, r in indexed if r["attribution"] == raw][:n]
        out += [{"rank0": rank0, "band": label, **dict(r)} for rank0, r in matches]
    out += [{"rank0": rank0, "band": "good", **dict(r)} for rank0, r in indexed[-n:]]
    return out


def run(
    conn: sqlite3.Connection,
    out_dir: Path,
    images_dir: Path | None = None,
    cands: list[dict] | None = None,
) -> dict[str, int]:
    """Render every banded frame and write an index. Returns counts per band.

    `cands` defaults to `candidates(conn)` (the three percentile bands).
    Pass `attribution_candidates(conn)` instead to render the attribution
    sanity-check sample under its own bucket names, reusing this same
    render/caption/index-writing loop rather than a second copy of it
    (`KI-33`).
    """
    images_dir = images_dir if images_dir is not None else config.IMAGES_DIR
    # `register`'s positions composed `upto="position"`: diagnostics judge the
    # un-overridden geometry `register_jump` measured, not the film (which since
    # turn 40 is placed by the ORB solve).
    seq = FrameSequence.load(conn, source="register")

    cands = cands if cands is not None else candidates(conn)
    out_dir.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    index_rows: list[dict] = []

    for n, c in enumerate(cands, 1):
        pid = c["product_id"]
        i = seq.index(pid)
        if i is None or i == 0:
            # Not in this run's render list, or no predecessor to pair with --
            # should not happen for a frame `register_jump` itself ranked
            # (it walked this identical list), but never silently mispair.
            print(
                f"[jump_triage] WARNING: {pid} has no predecessor in the frame sequence; skipping"
            )
            continue
        prior_row, current_row = seq.window(pid, before=1, upto="position")

        caption = [
            f"frame {i:05d}  {c['band']}",
            f"pid    {pid}  (prior {prior_row['product_id']})",
            f"delta_e={_fmt(c['delta_e'])}px  [{c['attribution']}]",
            f"shift={_fmt(c['shift_px'])}px  dtarget={_fmt(c['dtarget_px'])}px",
            f"agreement={c['agreement']:.2f}" if c["agreement"] is not None else "agreement=n/a",
        ]
        img = render_pair(prior_row, current_row, images_dir, caption)

        band_dir = out_dir / c["band"]
        band_dir.mkdir(exist_ok=True)
        img.save(band_dir / f"{pid}.png")
        counts[c["band"]] = counts.get(c["band"], 0) + 1

        index_rows.append(
            {
                "product_id": pid,
                "prior_product_id": prior_row["product_id"],
                "frame_number": i,
                "band": c["band"],
                "rank0": c["rank0"],
                "e": round(c["e"], 1) if c["e"] is not None else "",
                "delta_e": round(c["delta_e"], 1),
                "shift_px": round(c["shift_px"], 1) if c["shift_px"] is not None else "",
                "dtarget_px": round(c["dtarget_px"], 1) if c["dtarget_px"] is not None else "",
                "attribution": c["attribution"],
                "agreement": round(c["agreement"], 3) if c["agreement"] is not None else "",
                "candidate_rank": c["candidate_rank"],
                "status": c["status"],
            }
        )
        if n % 100 == 0:
            print(f"[jump_triage] {n}/{len(cands)}")

    if index_rows:
        with (out_dir / "index.csv").open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(INDEX_COLUMNS))
            w.writeheader()
            w.writerows(index_rows)
    return counts
