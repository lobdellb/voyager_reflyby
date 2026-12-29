import json

import pytest

from voyager_flyby import db
from voyager_flyby.stages.ingest import SCHEMA as METADATA_SCHEMA
from voyager_flyby.stages.qc import MARKED_BAD_FORMAT, QcStage, bad_ids, load_labels


@pytest.fixture(autouse=True)
def no_real_marks(tmp_path, monkeypatch):
    """QC reads the annotation tool's marks file by default; keep tests off the real one."""
    from voyager_flyby import config

    monkeypatch.setattr(config, "MARKED_BAD_JSON", tmp_path / "no_marks.json")


def _label(verdict, **extra):
    return {"verdict": verdict, "triage_class": "banded", "note": "", **extra}


@pytest.fixture
def labels_json(tmp_path):
    path = tmp_path / "labels.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "labels": {
                    "BAD00001_GEOMED": _label("bad"),
                    "BAD00002_GEOMED": _label("bad"),
                    # Reviewed and kept: a verdict of "good" is not a flag.
                    "GOOD0001_GEOMED": _label("good", dwell_candidate=True),
                    # KI-16: pristine source, wrong pointing. Labelled good, so
                    # it stays is_used and renders blank until the pointing is
                    # fixed -- verdict describes the source, not renderability.
                    "POINT001_GEOMED": _label("good", triage_class="pointing"),
                    # Never resolved to a verdict; must not be treated as bad.
                    "UNSURE01_GEOMED": _label(None),
                },
            }
        )
    )
    return path


def _insert(conn, product_id, target):
    conn.execute(
        "INSERT INTO image_metadata (product_id, target_name) VALUES (?, ?)",
        (product_id, target),
    )


@pytest.fixture
def populated(conn):
    conn.execute(METADATA_SCHEMA)
    _insert(conn, "GOOD0001_GEOMED", "SATURN")
    _insert(conn, "BAD00001_GEOMED", "SATURN")
    _insert(conn, "BAD00002_GEOMED", "SATURN")
    _insert(conn, "POINT001_GEOMED", "SATURN")
    _insert(conn, "UNSURE01_GEOMED", "SATURN")
    _insert(conn, "NEVER001_GEOMED", "SATURN")  # never reviewed at all
    _insert(conn, "DARK0001_GEOMED", "DARK")
    _insert(conn, "MOON0001_GEOMED", "TITAN")
    conn.commit()
    return conn


def test_only_a_bad_verdict_is_a_flag(labels_json):
    assert bad_ids(load_labels(labels_json)) == {"BAD00001_GEOMED", "BAD00002_GEOMED"}


def test_qc_truth_table(populated, labels_json):
    QcStage(labels_json=labels_json).run(populated)
    rows = {
        r["product_id"]: r
        for r in populated.execute(
            "SELECT product_id, is_hand_flagged_bad, is_saturn_target, is_used FROM image_metadata"
        )
    }
    #                 product              bad  saturn  used
    expectations = {
        "GOOD0001_GEOMED": (0, 1, 1),
        "BAD00001_GEOMED": (1, 1, 0),
        "BAD00002_GEOMED": (1, 1, 0),
        "POINT001_GEOMED": (0, 1, 1),  # good source, broken geometry: kept
        "UNSURE01_GEOMED": (0, 1, 1),  # no verdict is not a bad verdict
        "NEVER001_GEOMED": (0, 1, 1),  # absent from the file: nothing known against it
        "DARK0001_GEOMED": (0, 0, 0),
        "MOON0001_GEOMED": (0, 0, 0),  # strictly SATURN: no moons
    }
    for pid, (bad, saturn, used) in expectations.items():
        row = rows[pid]
        assert row["is_hand_flagged_bad"] == bad, pid
        assert row["is_saturn_target"] == saturn, pid
        assert row["is_used"] == used, pid


def test_unreviewed_products_are_kept(populated, labels_json):
    """The load-bearing rule: absence means "nothing known against it".

    The labels file covers 245 of ~14,700 products. Treating an absent product as
    bad would empty the film.
    """
    QcStage(labels_json=labels_json).run(populated)
    kept = populated.execute("SELECT COUNT(*) FROM image_metadata WHERE is_used = 1").fetchone()[0]
    assert kept == 4  # every SATURN row except the two labelled bad


def test_qc_records_state_and_skips_done(populated, labels_json, capsys):
    stage = QcStage(labels_json=labels_json)
    stage.run(populated)
    assert len(db.done_ids(populated, "qc")) == 8
    capsys.readouterr()
    stage.run(populated)
    assert "processed 0 rows" in capsys.readouterr().out


def test_qc_dirty_reruns_everything(populated, labels_json, capsys):
    stage = QcStage(labels_json=labels_json)
    stage.run(populated)
    db.clear_state(populated, "qc")
    capsys.readouterr()
    stage.run(populated)
    assert "processed 8 rows" in capsys.readouterr().out


def test_qc_reports_how_many_labels_matched(populated, labels_json, capsys):
    """A mis-keyed labels file flags nothing and otherwise looks like a clean run."""
    QcStage(labels_json=labels_json).run(populated)
    out = capsys.readouterr().out
    assert "5 product(s), 2 bad" in out
    assert "5 matched" in out


@pytest.mark.parametrize("doc", ['["A_GEOMED"]', '{"not": "labels"}', '{"labels": []}'])
def test_qc_rejects_a_malformed_document(populated, tmp_path, doc):
    path = tmp_path / "labels.json"
    path.write_text(doc)
    with pytest.raises(ValueError, match="labels"):
        QcStage(labels_json=path).run(populated)


def test_the_checked_in_labels_file_loads_and_is_the_one_qc_reads():
    from voyager_flyby import config

    labels = load_labels(config.IMAGE_QUALITY_LABELS_JSON)
    assert len(labels) > 200
    assert bad_ids(labels)
    assert all(v.get("verdict") in ("good", "bad", None) for v in labels.values())


def test_qc_and_the_triage_tools_read_the_same_file():
    """One source of truth. Two loaders reading two files is the KI-17 defect."""
    from voyager_flyby import config, triage

    assert triage.load_labels() == load_labels(config.IMAGE_QUALITY_LABELS_JSON)


def _marks(path, *product_ids):
    path.write_text(
        json.dumps(
            {"format": MARKED_BAD_FORMAT, "description": "", "marks": {p: {} for p in product_ids}}
        )
    )
    return path


def test_a_frame_marked_bad_in_the_annotation_tool_is_flagged_and_dropped(
    populated, labels_json, tmp_path, capsys
):
    marks = _marks(tmp_path / "marked_bad.json", "GOOD0001_GEOMED", "NOT_IN_DB_GEOMED")
    QcStage(labels_json=labels_json, marked_bad_json=marks).run(populated)
    row = populated.execute(
        "SELECT is_hand_flagged_bad, is_used FROM image_metadata "
        "WHERE product_id = 'GOOD0001_GEOMED'"
    ).fetchone()
    assert tuple(row) == (1, 0)
    kept = populated.execute(
        "SELECT is_used FROM image_metadata WHERE product_id = 'NEVER001_GEOMED'"
    ).fetchone()
    assert kept[0] == 1
    assert "marked bad in the annotation tool: 2 product(s), 1 matched" in capsys.readouterr().out


def test_unmarking_a_frame_and_rerunning_qc_brings_it_back(populated, labels_json, tmp_path):
    marks = _marks(tmp_path / "marked_bad.json", "GOOD0001_GEOMED")
    QcStage(labels_json=labels_json, marked_bad_json=marks).run(populated)
    _marks(marks)
    db.clear_state(populated, "qc")
    QcStage(labels_json=labels_json, marked_bad_json=marks).run(populated)
    row = populated.execute(
        "SELECT is_used FROM image_metadata WHERE product_id = 'GOOD0001_GEOMED'"
    ).fetchone()
    assert row[0] == 1


def test_qc_without_a_marks_file_flags_nothing_extra(populated, labels_json, tmp_path):
    QcStage(labels_json=labels_json, marked_bad_json=tmp_path / "absent.json").run(populated)
    n = populated.execute("SELECT COUNT(*) FROM image_metadata WHERE is_hand_flagged_bad = 1")
    assert n.fetchone()[0] == 2
