"""Pipeline registry, dirty/cascade, resumability."""

from voyager_flyby import db
from voyager_flyby.pipeline import (
    mark_dirty,
    run_stage,
    topological_order,
    transitive_dependents,
)
from voyager_flyby.stages import ingest as ingest_mod  # noqa: F401


def test_topo_order():
    # Full registry (run-all): all stages in dependency order
    order = topological_order()
    assert order.index("ingest") < order.index("qc")
    assert order.index("qc") < order.index("cog")
    assert order.index("ingest") < order.index("normalize")
    assert order.index("ingest") < order.index("opus")
    # Dependency cone of cog only (no normalize/opus)
    cone = topological_order(through="cog")
    assert set(cone) == {"ingest", "qc", "cog"}


def test_transitive_dependents():
    deps = set(transitive_dependents("ingest"))
    assert "qc" in deps
    assert "normalize" in deps
    assert "cog" in deps
    assert "opus" in deps


def test_mark_dirty_cascade(mem_db):
    for stage, pid in [
        ("ingest", "A"),
        ("qc", "A"),
        ("normalize", "A"),
        ("cog", "A"),
    ]:
        db.mark_completed(mem_db, stage, pid)
    mem_db.commit()
    counts = mark_dirty(mem_db, "qc", cascade=True)
    assert counts["qc"] == 1
    assert counts.get("normalize", 0) == 1
    assert counts.get("cog", 0) == 1
    assert db.is_completed(mem_db, "ingest", "A")
    assert not db.is_completed(mem_db, "qc", "A")


def test_stage_resumability(mem_db, tmp_dirs, mini_volume):
    r1 = run_stage(
        "ingest",
        conn=mem_db,
        archives=[mini_volume],
        images_dir=tmp_dirs["images"],
    )
    assert r1["new"] > 0
    r2 = run_stage(
        "ingest",
        conn=mem_db,
        archives=[mini_volume],
        images_dir=tmp_dirs["images"],
    )
    assert r2["new"] == 0

    # missing pickle forces redo
    pids = list(db.completed_product_ids(mem_db, "ingest"))
    pkl = tmp_dirs["images"] / f"{pids[0]}.pkl"
    pkl.unlink()
    r3 = run_stage(
        "ingest",
        conn=mem_db,
        archives=[mini_volume],
        images_dir=tmp_dirs["images"],
    )
    assert r3["new"] >= 1
    assert pkl.is_file()
