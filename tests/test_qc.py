import json

import pytest

from voyager_flyby import db
from voyager_flyby.stages.ingest import SCHEMA as METADATA_SCHEMA
from voyager_flyby.stages.qc import QcStage, load_bad_list


@pytest.fixture
def bad_json(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(["BAD00001_GEOMED.IMG", "BAD00002_GEOMED"]))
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
    _insert(conn, "BAD00001_GEOMED", "SATURN")  # hand-flagged (with .IMG in the JSON)
    _insert(conn, "BAD00002_GEOMED", "SATURN")  # hand-flagged (bare in the JSON)
    _insert(conn, "DARK0001_GEOMED", "DARK")
    _insert(conn, "MOON0001_GEOMED", "TITAN")
    _insert(conn, "BAD00003_GEOMED", "DARK")  # not in bad list, wrong target
    conn.commit()
    return conn


def test_bad_list_entries_are_normalized(bad_json):
    assert load_bad_list(bad_json) == {"BAD00001_GEOMED", "BAD00002_GEOMED"}


def test_qc_truth_table(populated, bad_json):
    QcStage(bad_images_json=bad_json).run(populated)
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
        "DARK0001_GEOMED": (0, 0, 0),
        "MOON0001_GEOMED": (0, 0, 0),  # strictly SATURN: no moons
        "BAD00003_GEOMED": (0, 0, 0),
    }
    for pid, (bad, saturn, used) in expectations.items():
        row = rows[pid]
        assert row["is_hand_flagged_bad"] == bad, pid
        assert row["is_saturn_target"] == saturn, pid
        assert row["is_used"] == used, pid


def test_qc_records_state_and_skips_done(populated, bad_json, capsys):
    stage = QcStage(bad_images_json=bad_json)
    stage.run(populated)
    assert len(db.done_ids(populated, "qc")) == 6
    capsys.readouterr()
    stage.run(populated)
    assert "processed 0 rows" in capsys.readouterr().out


def test_qc_dirty_reruns_everything(populated, bad_json, capsys):
    stage = QcStage(bad_images_json=bad_json)
    stage.run(populated)
    db.clear_state(populated, "qc")
    capsys.readouterr()
    stage.run(populated)
    assert "processed 6 rows" in capsys.readouterr().out


def test_qc_rejects_non_list_json(populated, tmp_path):
    path = tmp_path / "bad.json"
    path.write_text('{"not": "a list"}')
    with pytest.raises(ValueError, match="JSON list"):
        QcStage(bad_images_json=path).run(populated)
