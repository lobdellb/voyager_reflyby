"""Tests for `jump_triage.py`: banding and the red/green overlay render."""

import pickle
import sqlite3

import numpy as np

from voyager_flyby import config, jump_triage
from voyager_flyby.stages.ingest import pickle_path
from voyager_flyby.stages.register import SCHEMA as REGISTER_SCHEMA
from voyager_flyby.stages.register_jump import SCHEMA as REGISTER_JUMP_SCHEMA

# --------------------------------------------------------------------------
# band_for_rank(): pure, no DB
# --------------------------------------------------------------------------


def test_band_for_rank_matches_configured_fractions():
    n = 1000
    worst_n = round(n * config.REGISTER_JUMP_WORST_FRAC)
    next_n = round(n * config.REGISTER_JUMP_NEXT_FRAC)
    best_n = round(n * config.REGISTER_JUMP_BEST_FRAC)

    bands = [jump_triage.band_for_rank(i, n) for i in range(n)]
    assert bands.count("worst_10pct") == worst_n
    assert bands.count("next_10pct") == next_n
    assert bands.count("best_50pct") == best_n
    assert bands.count(None) == n - worst_n - next_n - best_n

    # Worst first, then next, then the unrendered middle, then best -- no
    # frame appears in more than one band, no gap is skipped.
    assert bands[0] == "worst_10pct"
    assert bands[worst_n] == "next_10pct"
    assert bands[-1] == "best_50pct"


def test_band_for_rank_boundaries_are_exact(monkeypatch):
    monkeypatch.setattr(config, "REGISTER_JUMP_WORST_FRAC", 0.25)
    monkeypatch.setattr(config, "REGISTER_JUMP_NEXT_FRAC", 0.25)
    monkeypatch.setattr(config, "REGISTER_JUMP_BEST_FRAC", 0.25)
    n = 4
    assert [jump_triage.band_for_rank(i, n) for i in range(n)] == [
        "worst_10pct",
        "next_10pct",
        None,
        "best_50pct",
    ]


# --------------------------------------------------------------------------
# candidates(): the register_jump/register join, banded
# --------------------------------------------------------------------------


def test_ranked_jumps_is_the_full_list_unbanded():
    """`candidates` pre-filters to the three canned bands; `ranked_jumps`
    (turn 31, shared with `annotate.ranked_group`) must not -- every frame
    with a measured jump comes back, worst first."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(REGISTER_SCHEMA)
    conn.executescript(REGISTER_JUMP_SCHEMA)
    for i, delta_e in enumerate([400.0, 300.0, 200.0, 100.0]):
        pid = f"P{i}"
        conn.execute("INSERT INTO register (product_id, status) VALUES (?, 'chained')", (pid,))
        conn.execute(
            "INSERT INTO register_jump (product_id, e, delta_e, shift_px, dtarget_px, attribution) "
            "VALUES (?, ?, ?, 10.0, 10.0, 'both')",
            (pid, delta_e, delta_e),
        )
    conn.commit()
    assert [r["product_id"] for r in jump_triage.ranked_jumps(conn)] == ["P0", "P1", "P2", "P3"]


def test_candidates_joins_register_and_bands_by_rank(monkeypatch):
    monkeypatch.setattr(config, "REGISTER_JUMP_WORST_FRAC", 0.25)
    monkeypatch.setattr(config, "REGISTER_JUMP_NEXT_FRAC", 0.25)
    monkeypatch.setattr(config, "REGISTER_JUMP_BEST_FRAC", 0.25)

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(REGISTER_SCHEMA)
    conn.executescript(REGISTER_JUMP_SCHEMA)
    for i, delta_e in enumerate([400.0, 300.0, 200.0, 100.0]):  # descending
        pid = f"P{i}"
        conn.execute(
            "INSERT INTO register (product_id, status, agreement, candidate_rank) "
            "VALUES (?, 'chained', 0.9, 0)",
            (pid,),
        )
        conn.execute(
            "INSERT INTO register_jump (product_id, e, delta_e, shift_px, dtarget_px, attribution) "
            "VALUES (?, ?, ?, 10.0, 10.0, 'both')",
            (pid, delta_e, delta_e),
        )
    conn.commit()

    cands = jump_triage.candidates(conn)
    assert [(c["product_id"], c["band"]) for c in cands] == [
        ("P0", "worst_10pct"),
        ("P1", "next_10pct"),
        ("P3", "best_50pct"),
    ]
    # the join actually reached register's columns, not just register_jump's
    assert cands[0]["agreement"] == 0.9


def test_candidates_excludes_chain_seeds():
    """A row with delta_e IS NULL (a chain seed) is never a candidate."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(REGISTER_SCHEMA)
    conn.executescript(REGISTER_JUMP_SCHEMA)
    conn.execute(
        "INSERT INTO register (product_id, status, agreement, candidate_rank) "
        "VALUES ('SEED', 'seeded', NULL, NULL)"
    )
    conn.execute(
        "INSERT INTO register_jump (product_id, e, delta_e, shift_px, dtarget_px, attribution) "
        "VALUES ('SEED', 0.0, NULL, NULL, NULL, 'n/a')"
    )
    conn.commit()
    assert jump_triage.candidates(conn) == []


def test_attribution_candidates_buckets_by_class_and_adds_a_good_control():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(REGISTER_SCHEMA)
    conn.executescript(REGISTER_JUMP_SCHEMA)
    # worst-first by delta_e; mixed attribution, plus two very-low-delta_e
    # frames that should only ever land in "good".
    rows = [
        ("BAD_C", 500.0, "correlator"),
        ("BAD_A", 400.0, "anchor"),
        ("BAD_BOTH", 300.0, "both"),
        ("MID_C", 200.0, "correlator"),
        ("MID_A", 150.0, "anchor"),
        ("CALM_1", 2.0, "anchor"),
        ("CALM_2", 1.0, "correlator"),
    ]
    for pid, delta_e, attrib in rows:
        conn.execute("INSERT INTO register (product_id, status) VALUES (?, 'chained')", (pid,))
        conn.execute(
            "INSERT INTO register_jump (product_id, e, delta_e, shift_px, dtarget_px, attribution) "
            "VALUES (?, ?, ?, 10.0, 10.0, ?)",
            (pid, delta_e, delta_e, attrib),
        )
    conn.commit()

    cands = jump_triage.attribution_candidates(conn, n=1)
    by_band = {c["band"]: c["product_id"] for c in cands}
    assert by_band["fail_correlator"] == "BAD_C"
    assert by_band["fail_anchor"] == "BAD_A"
    assert by_band["fail_both"] == "BAD_BOTH"
    assert by_band["good"] == "CALM_2"  # the single smallest delta_e overall


def test_attribution_candidates_n_caps_each_bucket():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(REGISTER_SCHEMA)
    conn.executescript(REGISTER_JUMP_SCHEMA)
    for i in range(10):
        pid = f"C{i}"
        delta_e = 100.0 - i
        conn.execute("INSERT INTO register (product_id, status) VALUES (?, 'chained')", (pid,))
        conn.execute(
            "INSERT INTO register_jump (product_id, e, delta_e, shift_px, dtarget_px, attribution) "
            "VALUES (?, ?, ?, 10.0, 10.0, 'correlator')",
            (pid, delta_e, delta_e),
        )
    conn.commit()

    cands = jump_triage.attribution_candidates(conn, n=3)
    assert sum(1 for c in cands if c["band"] == "fail_correlator") == 3
    assert sum(1 for c in cands if c["band"] == "good") == 3
    assert sum(1 for c in cands if c["band"] == "fail_anchor") == 0
    assert sum(1 for c in cands if c["band"] == "fail_both") == 0


# --------------------------------------------------------------------------
# canvas_u8() / the red-green composite: pixel-level checks
# --------------------------------------------------------------------------

_ROW = {
    "zoom": 1.0,
    "rotation_deg": 0.0,
    "center_row": 100.0,
    "center_col": 100.0,
    "p01": 0.0,
    "p99": 255.0,
}


def test_canvas_u8_places_and_rescales_like_export():
    image = np.full((200, 200), 50.0, dtype=np.float32)
    out = jump_triage.canvas_u8(image, _ROW)
    half = config.EXPORT_CANVAS_SIZE // 2
    assert out.shape == (config.EXPORT_CANVAS_SIZE, config.EXPORT_CANVAS_SIZE)
    assert out.dtype == np.uint8
    assert out[half, half] == 50  # 50/255*255, exact
    assert out[0, 0] == 0  # far outside the small source frame: fill (p01)


def test_composite_puts_prior_in_red_and_current_in_green():
    prior = np.full((200, 200), 50.0, dtype=np.float32)
    current = np.full((200, 200), 220.0, dtype=np.float32)
    r = jump_triage.canvas_u8(prior, _ROW)
    g = jump_triage.canvas_u8(current, _ROW)
    composite = np.stack([r, g, np.zeros_like(r)], axis=-1)
    half = config.EXPORT_CANVAS_SIZE // 2
    assert tuple(composite[half, half]) == (50, 220, 0)
    assert tuple(composite[0, 0]) == (0, 0, 0)


def test_render_pair_end_to_end(tmp_path):
    images_dir = tmp_path / "images"
    images_dir.mkdir()
    with open(pickle_path(images_dir, "PRIOR"), "wb") as f:
        pickle.dump(np.full((200, 200), 50.0, dtype=np.float32), f, protocol=5)
    with open(pickle_path(images_dir, "CURRENT"), "wb") as f:
        pickle.dump(np.full((200, 200), 220.0, dtype=np.float32), f, protocol=5)

    prior_row = {"product_id": "PRIOR", **_ROW}
    current_row = {"product_id": "CURRENT", **_ROW}

    img = jump_triage.render_pair(prior_row, current_row, images_dir, ["a caption line"])
    assert img.mode == "RGB"
    assert img.size == (config.EXPORT_CANVAS_SIZE, config.EXPORT_CANVAS_SIZE)
    half = config.EXPORT_CANVAS_SIZE // 2
    assert img.getpixel((half, half)) == (50, 220, 0)


def test_run_pairs_frames_composed_upto_register_not_override(
    conn, images_dir, tmp_path, monkeypatch
):
    """`run` pairs each ranked frame with its predecessor from the film's frame
    sequence, at `base + register` geometry: diagnostics judge what
    `register_jump` measured, so a saved hand override must not leak in."""
    from test_annotate import _frame, _schema

    from voyager_flyby import annotate

    _schema(conn)
    _frame(conn, images_dir, "F0", 0, status="seeded", zoom=2.0)
    _frame(conn, images_dir, "F1", 1, e=400.0, delta_e=400.0, zoom=2.0)
    conn.execute(
        "UPDATE register SET drow = 7.0, dcol = -3.0, canvas_drow = 14.0, canvas_dcol = -6.0"
    )
    conn.commit()
    annotate.save_from_delta(
        conn,
        "F1",
        canvas_drow=40.0,
        canvas_dcol=40.0,
        rotation_delta_deg=2.0,
        scale_factor=1.1,
        auto_refined=False,
        e_at_flag=None,
        delta_e_at_flag=None,
        attribution_at_flag=None,
    )

    seen = []

    def fake_render_pair(prior_row, current_row, images_dir, caption_lines):
        seen.append((prior_row, current_row))
        return jump_triage.Image.new("RGB", (4, 4))

    monkeypatch.setattr(jump_triage, "render_pair", fake_render_pair)
    cands = jump_triage.attribution_candidates(conn, n=1)
    counts = jump_triage.run(conn, tmp_path / "out", images_dir, cands=cands)

    assert sum(counts.values()) == len(seen) >= 1
    for prior_row, current_row in seen:
        assert (prior_row["product_id"], current_row["product_id"]) == ("F0", "F1")
        for row in (prior_row, current_row):
            assert row["center_row"] == 507.0 and row["center_col"] == 497.0
            assert row["zoom"] == 2.0 and row["rotation_deg"] == 0.0
