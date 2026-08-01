"""QC truth-table tests."""

from datetime import UTC, datetime

from voyager_flyby.stages.qc import evaluate_row
from voyager_flyby.stages.qc import run as run_qc


def test_evaluate_used_true():
    flags = evaluate_row(
        product_id="C1_GEOMED.IMG",
        target_name="SATURN",
        image_time=datetime(1980, 11, 1, tzinfo=UTC),
        image_lines=1000,
        image_line_samples=1000,
        bad_list=set(),
    )
    assert flags["is_used"] == 1
    assert flags["is_saturn_target"] == 1
    assert flags["has_image_time"] == 1
    assert flags["is_expected_shape"] == 1
    assert flags["is_hand_flagged_bad"] == 0


def test_saturn_wrong_shape_unused():
    flags = evaluate_row(
        product_id="C1_GEOMED.IMG",
        target_name="SATURN",
        image_time=datetime(1980, 11, 1, tzinfo=UTC),
        image_lines=800,
        image_line_samples=800,
        bad_list=set(),
    )
    assert flags["is_expected_shape"] == 0
    assert flags["is_used"] == 0


def test_saturn_null_time_unused():
    flags = evaluate_row(
        product_id="C1_GEOMED.IMG",
        target_name="SATURN",
        image_time=None,
        image_lines=1000,
        image_line_samples=1000,
        bad_list=set(),
    )
    assert flags["has_image_time"] == 0
    assert flags["is_used"] == 0


def test_null_target_not_saturn():
    flags = evaluate_row(
        product_id="C1_GEOMED.IMG",
        target_name=None,
        image_time=datetime(1980, 11, 1, tzinfo=UTC),
        image_lines=1000,
        image_line_samples=1000,
        bad_list=set(),
    )
    assert flags["is_saturn_target"] == 0
    assert flags["is_used"] == 0


def test_hand_flagged():
    flags = evaluate_row(
        product_id="BAD.IMG",
        target_name="SATURN",
        image_time=datetime(1980, 11, 1, tzinfo=UTC),
        image_lines=1000,
        image_line_samples=1000,
        bad_list={"BAD.IMG"},
    )
    assert flags["is_hand_flagged_bad"] == 1
    assert flags["is_used"] == 0


def test_qc_run(mem_db, tmp_dirs):
    mem_db.execute(
        """
        INSERT INTO image_metadata (
            product_id, target_name, instrument_name, image_time,
            image_lines, image_line_samples
        ) VALUES
        ('GOOD.IMG', 'SATURN', 'NA', ?, 1000, 1000),
        ('SHAPE.IMG', 'SATURN', 'NA', ?, 800, 800),
        ('DARK.IMG', 'DARK', 'NA', NULL, 1000, 1000)
        """,
        (datetime(1980, 11, 1, tzinfo=UTC), datetime(1980, 11, 1, tzinfo=UTC)),
    )
    mem_db.commit()
    run_qc(mem_db, bad_list_path=tmp_dirs["inputs"] / "saturn_bad_images.json")
    used = {
        r["product_id"]: r["is_used"]
        for r in mem_db.execute("SELECT product_id, is_used FROM image_metadata").fetchall()
    }
    assert used["GOOD.IMG"] == 1
    assert used["SHAPE.IMG"] == 0
    assert used["DARK.IMG"] == 0
