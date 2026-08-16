from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from voyager_flyby import config
from voyager_flyby.db import connect
from voyager_flyby.stages.ingest import ensure_schema
from voyager_flyby.stages.qc import QcStage


def _insert_row(
    connection,
    product_id: str,
    *,
    target_name: str | None = "SATURN",
    image_time: datetime | None = datetime(1980, 11, 12, tzinfo=UTC),
    shape: tuple[int, int] = (1000, 1000),
) -> None:
    connection.execute(
        """
        INSERT INTO image_metadata (
            product_id, instrument_name, target_name, image_time, pvl_json,
            image_lines, image_line_samples
        )
        VALUES (?, ?, ?, ?, '{}', ?, ?)
        """,
        (
            product_id,
            config.INSTRUMENT_NA,
            target_name,
            image_time,
            *shape,
        ),
    )
    connection.commit()


def _bad_list(tmp_path: Path, values: list[str]) -> Path:
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(values), encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("product_id", "target", "time", "shape", "expected"),
    [
        ("GOOD.IMG", "SATURN", datetime(1980, 1, 1, tzinfo=UTC), (1000, 1000), 1),
        ("BAD.IMG", "SATURN", datetime(1980, 1, 1, tzinfo=UTC), (1000, 1000), 0),
        ("MOON.IMG", "IAPETUS", datetime(1980, 1, 1, tzinfo=UTC), (1000, 1000), 0),
        ("NULL_TARGET.IMG", None, datetime(1980, 1, 1, tzinfo=UTC), (1000, 1000), 0),
        ("UNTIMED.IMG", "SATURN", None, (1000, 1000), 0),
        ("ODD.IMG", "SATURN", datetime(1980, 1, 1, tzinfo=UTC), (800, 800), 0),
    ],
)
def test_qc_truth_table(
    tmp_path: Path,
    product_id: str,
    target: str | None,
    time: datetime | None,
    shape: tuple[int, int],
    expected: int,
) -> None:
    connection = connect(":memory:")
    ensure_schema(connection)
    _insert_row(
        connection,
        product_id,
        target_name=target,
        image_time=time,
        shape=shape,
    )
    stage = QcStage(bad_images_path=_bad_list(tmp_path, ["BAD.IMG"]))

    stage.run(connection)

    row = connection.execute(
        "SELECT * FROM image_metadata WHERE product_id = ?",
        (product_id,),
    ).fetchone()
    assert row["is_hand_flagged_bad"] == int(product_id == "BAD.IMG")
    assert row["is_saturn_target"] == int(target == "SATURN")
    assert row["has_image_time"] == int(time is not None)
    assert row["is_expected_shape"] == int(shape == (1000, 1000))
    assert row["is_used"] == expected


def test_bad_list_must_be_unique_string_list(tmp_path: Path) -> None:
    connection = connect(":memory:")
    ensure_schema(connection)

    with pytest.raises(ValueError, match="duplicate"):
        QcStage(bad_images_path=_bad_list(tmp_path, ["P", "P"])).run(connection)
