from __future__ import annotations

import json
from datetime import UTC, datetime
from itertools import product
from pathlib import Path

import pytest

from voyager_flyby import db, pipeline
from voyager_flyby.stages import ingest, qc

QC_COLUMNS = (
    "is_hand_flagged_bad",
    "is_saturn_target",
    "has_image_time",
    "is_expected_shape",
    "is_used",
)


def _connection(tmp_path: Path):
    connection = db.connect(tmp_path / "cache.sqlite")
    ingest.setup_schema(connection)
    return connection


def _insert_metadata(
    connection,
    product_id: str,
    *,
    target_name: str | None = "SATURN",
    image_time: datetime | None = datetime(1980, 11, 12, tzinfo=UTC),
    shape: tuple[int | None, int | None] = (1000, 1000),
) -> None:
    connection.execute(
        """
        INSERT INTO image_metadata (
            product_id, target_name, instrument_name, image_time, pvl_json,
            image_lines, image_line_samples
        ) VALUES (?, ?, 'ISS', ?, '{}', ?, ?)
        """,
        (product_id, target_name, image_time, *shape),
    )
    connection.commit()


def _write_bad_list(path: Path, entries) -> Path:
    path.write_text(json.dumps(entries), encoding="utf-8")
    return path


def _qc_values(connection, product_id: str) -> tuple[int, ...]:
    row = connection.execute(
        f"SELECT {', '.join(QC_COLUMNS)} FROM image_metadata WHERE product_id = ?",
        (product_id,),
    ).fetchone()
    assert row is not None
    return tuple(row[column] for column in QC_COLUMNS)


def test_load_bad_product_ids_accepts_product_ids_and_historical_img_names(
    tmp_path: Path,
) -> None:
    bad_list = _write_bad_list(
        tmp_path / "bad.json",
        ["BARE_GEOMED", "HISTORICAL_GEOMED.IMG", "LOWER_GEOMED.img"],
    )

    assert qc.load_bad_product_ids(bad_list) == {
        "BARE_GEOMED",
        "HISTORICAL_GEOMED",
        "LOWER_GEOMED",
    }


def test_checked_in_bad_image_list_is_valid_and_canonicalized() -> None:
    product_ids = qc.load_bad_product_ids()

    assert "C3473306_GEOMED" in product_ids
    assert "C3473306_GEOMED.IMG" not in product_ids
    assert len(product_ids) == 119


@pytest.mark.parametrize(
    ("contents", "message"),
    [
        ("not JSON", "invalid JSON"),
        (json.dumps({"bad": []}), "must be a JSON list"),
        (json.dumps(["GOOD", 7]), "entry 1 must be a string"),
        (json.dumps([""]), "entry 0 must not be empty"),
        (json.dumps([".IMG"]), "entry 0 has no product ID"),
    ],
)
def test_bad_image_list_validation(tmp_path: Path, contents: str, message: str) -> None:
    path = tmp_path / "bad.json"
    path.write_text(contents, encoding="utf-8")

    with pytest.raises(qc.QCError, match=message):
        qc.load_bad_product_ids(path)


def test_missing_bad_image_list_is_actionable(tmp_path: Path) -> None:
    with pytest.raises(qc.QCError, match="cannot read Saturn bad-image list"):
        qc.load_bad_product_ids(tmp_path / "missing.json")


def test_full_four_input_truth_table_and_completion_markers(tmp_path: Path) -> None:
    connection = _connection(tmp_path)
    bad_ids = []
    expected = {}
    for flagged, saturn, timed, shaped in product((False, True), repeat=4):
        product_id = f"P{int(flagged)}{int(saturn)}{int(timed)}{int(shaped)}"
        if flagged:
            bad_ids.append(f"{product_id}.IMG")
        _insert_metadata(
            connection,
            product_id,
            target_name="SATURN" if saturn else "TITAN",
            image_time=datetime(1980, 11, 12, tzinfo=UTC) if timed else None,
            shape=(1000, 1000) if shaped else (800, 800),
        )
        expected[product_id] = (
            int(flagged),
            int(saturn),
            int(timed),
            int(shaped),
            int(not flagged and saturn and timed and shaped),
        )
    bad_list = _write_bad_list(tmp_path / "bad.json", bad_ids)

    processed = qc.run(bad_images_json=bad_list, connection=connection)

    assert processed == tuple(sorted(expected))
    assert qc.eligible_product_ids(connection) == tuple(sorted(expected))
    for product_id, values in expected.items():
        assert _qc_values(connection, product_id) == values
    assert db.completed_product_ids(connection, "qc") == set(expected)


def test_null_target_and_null_dimensions_are_independent_reasons(
    tmp_path: Path,
) -> None:
    connection = _connection(tmp_path)
    _insert_metadata(connection, "NULL_TARGET", target_name=None)
    _insert_metadata(connection, "NULL_LINES", shape=(None, 1000))
    _insert_metadata(connection, "NULL_SAMPLES", shape=(1000, None))

    qc.run(
        bad_images_json=_write_bad_list(tmp_path / "bad.json", []),
        connection=connection,
    )

    assert _qc_values(connection, "NULL_TARGET") == (0, 0, 1, 1, 0)
    assert _qc_values(connection, "NULL_LINES") == (0, 1, 1, 0, 0)
    assert _qc_values(connection, "NULL_SAMPLES") == (0, 1, 1, 0, 0)


def test_saturn_800_frame_and_untimed_full_size_saturn_are_rejected(
    tmp_path: Path,
) -> None:
    connection = _connection(tmp_path)
    _insert_metadata(connection, "SATURN_800", shape=(800, 800))
    _insert_metadata(connection, "SATURN_UNTIMED", image_time=None)

    qc.run(
        bad_images_json=_write_bad_list(tmp_path / "bad.json", []),
        connection=connection,
    )

    assert _qc_values(connection, "SATURN_800") == (0, 1, 1, 0, 0)
    assert _qc_values(connection, "SATURN_UNTIMED") == (0, 1, 0, 1, 0)


def test_multiple_exclusion_reasons_remain_visible(tmp_path: Path) -> None:
    connection = _connection(tmp_path)
    _insert_metadata(
        connection,
        "EVERY_REASON",
        target_name="DARK",
        image_time=None,
        shape=(800, 800),
    )
    bad_list = _write_bad_list(tmp_path / "bad.json", ["EVERY_REASON"])

    qc.run(bad_images_json=bad_list, connection=connection)

    assert _qc_values(connection, "EVERY_REASON") == (1, 0, 0, 0, 0)


def test_completed_rows_are_skipped_on_ordinary_rerun(tmp_path: Path) -> None:
    connection = _connection(tmp_path)
    _insert_metadata(connection, "P1")
    empty = _write_bad_list(tmp_path / "bad.json", [])
    assert qc.run(bad_images_json=empty, connection=connection) == ("P1",)

    flagged = _write_bad_list(tmp_path / "bad.json", ["P1"])
    assert qc.run(bad_images_json=flagged, connection=connection) == ()
    assert _qc_values(connection, "P1") == (0, 1, 1, 1, 1)


def test_dirty_recomputes_every_row_after_curated_list_changes(tmp_path: Path) -> None:
    connection = _connection(tmp_path)
    _insert_metadata(connection, "NOW_BAD")
    _insert_metadata(connection, "STILL_GOOD")
    bad_list = _write_bad_list(tmp_path / "bad.json", [])
    assert qc.run(bad_images_json=bad_list, connection=connection) == (
        "NOW_BAD",
        "STILL_GOOD",
    )

    _write_bad_list(bad_list, ["NOW_BAD.IMG"])
    assert pipeline.mark_dirty("qc", connection=connection) == (
        pipeline.DirtyMarker("qc", "NOW_BAD"),
        pipeline.DirtyMarker("qc", "STILL_GOOD"),
    )
    assert qc.run(bad_images_json=bad_list, connection=connection) == (
        "NOW_BAD",
        "STILL_GOOD",
    )
    assert _qc_values(connection, "NOW_BAD") == (1, 1, 1, 1, 0)
    assert _qc_values(connection, "STILL_GOOD") == (0, 1, 1, 1, 1)


def test_metadata_update_and_completion_marker_are_atomic(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    connection = _connection(tmp_path)
    _insert_metadata(connection, "P1")
    bad_list = _write_bad_list(tmp_path / "bad.json", [])

    def fail_completion(*_args, **_kwargs):
        raise RuntimeError("simulated state-write failure")

    monkeypatch.setattr(pipeline.db, "record_completion", fail_completion)
    with pytest.raises(RuntimeError, match="simulated state-write failure"):
        qc.run(bad_images_json=bad_list, connection=connection)

    assert _qc_values(connection, "P1") == (None, None, None, None, None)
    assert db.completed_product_ids(connection, "qc") == set()
