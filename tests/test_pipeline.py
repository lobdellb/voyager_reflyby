from voyager_flyby.db import is_stage_completed, mark_stage_completed
from voyager_flyby.pipeline import get_transitive_downstream, mark_stage_dirty


def test_transitive_downstream():
    # Downstream of ingest is: qc, opus, horizons, normalize, cog
    down_ingest = get_transitive_downstream("ingest")
    assert "qc" in down_ingest
    assert "opus" in down_ingest
    assert "horizons" in down_ingest
    assert "normalize" in down_ingest
    assert "cog" in down_ingest

    # Downstream of qc is: normalize, cog
    down_qc = get_transitive_downstream("qc")
    assert "normalize" in down_qc
    assert "cog" in down_qc
    assert "ingest" not in down_qc
    assert "opus" not in down_qc

    # Downstream of normalize is empty
    down_norm = get_transitive_downstream("normalize")
    assert len(down_norm) == 0


def test_mark_dirty_no_cascade(db_conn):
    # Complete ingest and qc for a product
    pid = "C12345_GEOMED"
    mark_stage_completed(db_conn, "ingest", pid)
    mark_stage_completed(db_conn, "qc", pid)

    assert is_stage_completed(db_conn, "ingest", pid)
    assert is_stage_completed(db_conn, "qc", pid)

    # Dirty qc without cascade
    mark_stage_dirty(db_conn, "qc", pid, cascade=False)

    assert is_stage_completed(db_conn, "ingest", pid)  # Ingest should stay completed
    assert not is_stage_completed(db_conn, "qc", pid)  # QC should be cleared


def test_mark_dirty_with_cascade(db_conn):
    # Complete ingest, qc, and normalize for a product
    pid = "C12345_GEOMED"
    mark_stage_completed(db_conn, "ingest", pid)
    mark_stage_completed(db_conn, "qc", pid)
    mark_stage_completed(db_conn, "normalize", pid)

    assert is_stage_completed(db_conn, "ingest", pid)
    assert is_stage_completed(db_conn, "qc", pid)
    assert is_stage_completed(db_conn, "normalize", pid)

    # Dirty qc WITH cascade
    mark_stage_dirty(db_conn, "qc", pid, cascade=True)

    # qc and normalize should be cleared; ingest should remain done
    assert is_stage_completed(db_conn, "ingest", pid)
    assert not is_stage_completed(db_conn, "qc", pid)
    assert not is_stage_completed(db_conn, "normalize", pid)


def test_mark_dirty_whole_stage(db_conn):
    pid1 = "C111_GEOMED"
    pid2 = "C222_GEOMED"
    mark_stage_completed(db_conn, "ingest", pid1)
    mark_stage_completed(db_conn, "ingest", pid2)

    # Clear entire stage (passing empty product_id)
    mark_stage_dirty(db_conn, "ingest", product_id="", cascade=False)

    assert not is_stage_completed(db_conn, "ingest", pid1)
    assert not is_stage_completed(db_conn, "ingest", pid2)
