"""Tests for streamed, resumable Voyager ISS ingest."""

from __future__ import annotations

import io
import json
import pickle
import sqlite3
import tarfile
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest

from voyager_flyby import config
from voyager_flyby.db import list_completed_product_ids
from voyager_flyby.io.pvl import MissingRequiredFieldError
from voyager_flyby.io.vicar import VicarError
from voyager_flyby.pipeline import Pipeline
from voyager_flyby.stages import ingest as ingest_module
from voyager_flyby.stages.ingest import IngestError, IngestStage


def test_mini_volume_ingests_metadata_arrays_and_state(
    db_connection: sqlite3.Connection, tmp_path: Path
) -> None:
    source_dir, images_dir = build_mini_volume(tmp_path)
    stage = IngestStage(source_files_dir=source_dir, images_dir=images_dir)

    result = Pipeline([stage]).run(db_connection, "ingest")

    assert result[0].processed_product_ids == (
        "C_FULL_GEOMED",
        "C_OFFSIZE_GEOMED",
        "C_UNTIMED_GEOMED",
    )
    rows = db_connection.execute(
        "SELECT * FROM image_metadata ORDER BY product_id"
    ).fetchall()
    assert [row["product_id"] for row in rows] == [
        "C_FULL_GEOMED",
        "C_OFFSIZE_GEOMED",
        "C_UNTIMED_GEOMED",
    ]
    assert all(
        row["instrument_name"] in (config.INSTRUMENT_NA, config.INSTRUMENT_WA)
        for row in rows
    )
    assert all(
        row[column] is None
        for row in rows
        for column in (
            "is_hand_flagged_bad",
            "is_saturn_target",
            "has_image_time",
            "is_expected_shape",
            "is_used",
        )
    )

    by_product = {row["product_id"]: row for row in rows}
    full = by_product["C_FULL_GEOMED"]
    assert full["image_id"] == "IMG-1"
    assert full["target_name"] == "SATURN"
    assert full["filter_name"] == "CLEAR"
    assert full["image_time"] == datetime(1980, 11, 1, tzinfo=UTC)
    assert full["exposure_duration"] == pytest.approx(0.32)
    assert (full["image_lines"], full["image_line_samples"]) == (1000, 1000)

    untimed = by_product["C_UNTIMED_GEOMED"]
    assert untimed["image_time"] is None
    assert json.loads(untimed["pvl_json"])["IMAGE_TIME"] == "UNK"
    assert (untimed["image_lines"], untimed["image_line_samples"]) == (1000, 1000)

    offsize = by_product["C_OFFSIZE_GEOMED"]
    assert offsize["target_name"] == "IAPETUS"
    assert (offsize["image_lines"], offsize["image_line_samples"]) == (800, 800)
    assert json.loads(offsize["pvl_json"])["LINES"] == 1000
    assert json.loads(offsize["pvl_json"])["LINE_SAMPLES"] == 1000

    expected_shapes = {
        "C_FULL_GEOMED": ((1000, 1000), 11.0),
        "C_UNTIMED_GEOMED": ((1000, 1000), 22.0),
        "C_OFFSIZE_GEOMED": ((800, 800), 33.0),
    }
    for product_id, (shape, value) in expected_shapes.items():
        path = images_dir / f"{product_id}.pkl"
        assert path.read_bytes()[:2] == b"\x80\x05"
        with path.open("rb") as stream:
            image = pickle.load(stream)
        assert image.shape == shape
        assert image.dtype == np.float32
        assert image.flags.c_contiguous
        assert image[0, 0] == value

    assert list_completed_product_ids(db_connection, "ingest") == [
        "C_FULL_GEOMED",
        "C_OFFSIZE_GEOMED",
        "C_UNTIMED_GEOMED",
    ]


def test_image_metadata_has_exact_contract_columns(
    db_connection: sqlite3.Connection,
) -> None:
    IngestStage().setup(db_connection)
    columns = db_connection.execute("PRAGMA table_info(image_metadata)").fetchall()

    assert [column["name"] for column in columns] == [
        "product_id",
        "image_id",
        "target_name",
        "instrument_name",
        "filter_name",
        "image_time",
        "exposure_duration",
        "scan_mode_id",
        "gain_mode_id",
        "edit_mode_id",
        "pvl_json",
        "image_lines",
        "image_line_samples",
        "is_hand_flagged_bad",
        "is_saturn_target",
        "has_image_time",
        "is_expected_shape",
        "is_used",
    ]
    assert columns[0]["pk"] == 1
    assert next(c for c in columns if c["name"] == "image_time")["type"] == (
        "TIMESTAMP"
    )


def test_rerun_dirty_and_missing_pickle_recovery(
    db_connection: sqlite3.Connection,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source_dir, images_dir = build_mini_volume(tmp_path)
    stage = IngestStage(source_files_dir=source_dir, images_dir=images_dir)
    pipeline = Pipeline([stage])
    pipeline.run(db_connection, "ingest")

    original_decode = ingest_module.decode_vicar
    decoded: list[tuple[int, int]] = []

    def recording_decode(stream: object) -> np.ndarray:
        image = original_decode(stream)  # type: ignore[arg-type]
        decoded.append(image.shape)
        return image

    monkeypatch.setattr(ingest_module, "decode_vicar", recording_decode)

    second = pipeline.run(db_connection, "ingest")
    assert second[0].processed_product_ids == ()
    assert decoded == []

    pipeline.mark_dirty(db_connection, "ingest", product_id="C_FULL_GEOMED")
    dirty_run = pipeline.run(db_connection, "ingest")
    assert dirty_run[0].processed_product_ids == ("C_FULL_GEOMED",)
    assert decoded == [(1000, 1000)]

    decoded.clear()
    missing_path = images_dir / "C_OFFSIZE_GEOMED.pkl"
    missing_path.unlink()
    recovery = pipeline.run(db_connection, "ingest")
    assert recovery[0].processed_product_ids == ("C_OFFSIZE_GEOMED",)
    assert decoded == [(800, 800)]
    assert missing_path.is_file()


@pytest.mark.parametrize(
    ("case", "expected_error", "message"),
    [
        ("missing_required", MissingRequiredFieldError, "PRODUCT_ID"),
        ("missing_image", IngestError, "found 0"),
        ("multiple_images", IngestError, "found 2"),
        ("truncated_image", VicarError, "truncated VICAR payload"),
        ("unsafe_product", IngestError, "unsafe or invalid PRODUCT_ID"),
    ],
)
def test_structural_product_errors_never_mark_complete(
    db_connection: sqlite3.Connection,
    tmp_path: Path,
    case: str,
    expected_error: type[Exception],
    message: str,
) -> None:
    source_dir = tmp_path / "source"
    images_dir = tmp_path / "images"
    members = erroneous_members(case)
    write_tar(source_dir / "bad.tar.gz", members)
    pipeline = Pipeline(
        [IngestStage(source_files_dir=source_dir, images_dir=images_dir)]
    )

    with pytest.raises(expected_error, match=message):
        pipeline.run(db_connection, "ingest")

    assert list_completed_product_ids(db_connection, "ingest") == []
    assert (
        db_connection.execute("SELECT COUNT(*) FROM image_metadata").fetchone()[0] == 0
    )
    assert not list(images_dir.glob("*.pkl"))
    assert not list(images_dir.glob("*.tmp"))


def test_corrupt_archive_stops_before_writes(
    db_connection: sqlite3.Connection, tmp_path: Path
) -> None:
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    (source_dir / "corrupt.tar.gz").write_bytes(b"not a tar archive")
    stage = IngestStage(
        source_files_dir=source_dir,
        images_dir=tmp_path / "images",
    )

    with pytest.raises(tarfile.ReadError):
        Pipeline([stage]).run(db_connection, "ingest")

    assert list_completed_product_ids(db_connection, "ingest") == []
    assert (
        db_connection.execute("SELECT COUNT(*) FROM image_metadata").fetchone()[0] == 0
    )


def test_duplicate_product_ids_fail_during_label_pass(
    db_connection: sqlite3.Connection, tmp_path: Path
) -> None:
    source_dir = tmp_path / "source"
    members = [
        (
            "VOL/DATA/A/FIRST_GEOMED.LBL",
            pvl_label("DUPLICATE_GEOMED", target="SATURN"),
        ),
        (
            "VOL/DATA/B/SECOND_GEOMED.LBL",
            pvl_label("DUPLICATE_GEOMED", target="IAPETUS"),
        ),
    ]
    write_tar(source_dir / "duplicates.tar.gz", members)
    stage = IngestStage(
        source_files_dir=source_dir,
        images_dir=tmp_path / "images",
    )

    with pytest.raises(IngestError, match="duplicate product_id"):
        Pipeline([stage]).run(db_connection, "ingest")

    assert list_completed_product_ids(db_connection, "ingest") == []
    assert (
        db_connection.execute("SELECT COUNT(*) FROM image_metadata").fetchone()[0] == 0
    )


def test_post_cast_dtype_violation_never_marks_complete(
    db_connection: sqlite3.Connection,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source_dir = tmp_path / "source"
    images_dir = tmp_path / "images"
    write_tar(
        source_dir / "bad-cast.tar.gz",
        [
            (
                "VOL/DATA/A/BAD_GEOMED.LBL",
                pvl_label("BAD_GEOMED", target="SATURN"),
            ),
            ("VOL/DATA/A/BAD_GEOMED.IMG", vicar_image((2, 2), 1)),
        ],
    )

    class BrokenCast:
        def astype(self, dtype: object, *, copy: bool) -> np.ndarray:
            del dtype, copy
            return np.ones((2, 2), dtype=np.int16)

    monkeypatch.setattr(ingest_module, "decode_vicar", lambda stream: BrokenCast())

    stage = IngestStage(source_files_dir=source_dir, images_dir=images_dir)
    with pytest.raises(IngestError, match="post-cast dtype"):
        Pipeline([stage]).run(db_connection, "ingest")

    assert list_completed_product_ids(db_connection, "ingest") == []
    assert not list(images_dir.glob("*.pkl"))


def build_mini_volume(tmp_path: Path) -> tuple[Path, Path]:
    source_dir = tmp_path / "source"
    images_dir = tmp_path / "cache" / "images"
    members = [
        (
            "VGISS/DATA/A/C_FULL_GEOMED.LBL",
            pvl_label(
                "C_FULL_GEOMED",
                image_id="IMG-1",
                target="SATURN",
                instrument=config.INSTRUMENT_NA,
                image_time="1980-11-01T00:00:00Z",
                exposure="0.320 <SECONDS>",
            ),
        ),
        (
            "VGISS/DATA/A/C_FULL_GEOMED.IMG",
            vicar_image((1000, 1000), 11),
        ),
        (
            "VGISS/DATA/B/C_UNTIMED_GEOMED.LBL",
            pvl_label(
                "C_UNTIMED_GEOMED",
                target="DARK",
                instrument=config.INSTRUMENT_WA,
                image_time="UNK",
            ),
        ),
        (
            "VGISS/DATA/B/C_UNTIMED_GEOMED.IMG",
            vicar_image((1000, 1000), 22),
        ),
        (
            "VGISS/DATA/C/C_OFFSIZE_GEOMED.LBL",
            pvl_label(
                "C_OFFSIZE_GEOMED",
                target="IAPETUS",
                instrument=config.INSTRUMENT_WA,
                image_time="1980-11-12T00:00:00Z",
                lines=1000,
                samples=1000,
            ),
        ),
        (
            "VGISS/DATA/C/C_OFFSIZE_GEOMED.IMG",
            vicar_image((800, 800), 33),
        ),
        (
            "VGISS/DATA/D/NONISS_GEOMED.LBL",
            pvl_label(
                "NONISS_GEOMED",
                target="SATURN",
                instrument="INFRARED INTERFEROMETER SPECTROMETER",
            ),
        ),
        ("VGISS/BROWSE/X/PREVIEW_GEOMED.LBL", b"not valid PVL"),
        (
            "VGISS/DATA/E/RAW_PRODUCT.LBL",
            pvl_label("NOT_GEOMED", target="SATURN"),
        ),
    ]
    write_tar(source_dir / "nested" / "mini_volume.tar.gz", members)
    return source_dir, images_dir


def erroneous_members(case: str) -> list[tuple[str, bytes]]:
    label_path = "VOL/DATA/A/BAD_GEOMED.LBL"
    image_path = "VOL/DATA/A/BAD_GEOMED.IMG"
    product_id = "BAD_GEOMED"
    label = pvl_label(product_id, target="SATURN")
    image = vicar_image((3, 4), 7)
    if case == "missing_required":
        label = pvl_label(None, target="SATURN")
    elif case == "unsafe_product":
        label = pvl_label("../BAD_GEOMED", target="SATURN")
    elif case == "truncated_image":
        image = image[:-1]
    elif case not in {"missing_image", "multiple_images"}:
        raise AssertionError(f"unknown error fixture: {case}")

    members = [(label_path, label)]
    if case != "missing_image":
        members.append((image_path, image))
    if case == "multiple_images":
        members.append((image_path, image))
    return members


def pvl_label(
    product_id: str | None,
    *,
    target: str,
    instrument: str = config.INSTRUMENT_NA,
    image_id: str = "IMG",
    image_time: str = "1980-10-01T00:00:00Z",
    exposure: str = "1.0 <SECONDS>",
    lines: int = 1000,
    samples: int = 1000,
) -> bytes:
    statements = ["PDS_VERSION_ID = PDS3"]
    if product_id is not None:
        statements.append(f'PRODUCT_ID = "{product_id}"')
    statements.extend(
        [
            f'IMAGE_ID = "{image_id}"',
            f'TARGET_NAME = "{target}"',
            f'INSTRUMENT_NAME = "{instrument}"',
            'FILTER_NAME = "CLEAR"',
            f'IMAGE_TIME = "{image_time}"',
            f"EXPOSURE_DURATION = {exposure}",
            'SCAN_MODE_ID = "3:1"',
            'GAIN_MODE_ID = "LOW"',
            'EDIT_MODE_ID = "1:1"',
            f"LINES = {lines}",
            f"LINE_SAMPLES = {samples}",
            "END",
        ]
    )
    return ("\n".join(statements) + "\n").encode("ascii")


def vicar_image(shape: tuple[int, int], value: int) -> bytes:
    lines, samples = shape
    record_size = samples * 2
    label_size = record_size * ((512 + record_size - 1) // record_size)
    fields = (
        f"LBLSIZE={label_size} FORMAT='HALF' TYPE='IMAGE' "
        f"RECSIZE={record_size} ORG='BSQ' NL={lines} NS={samples} NB=1 "
        f"N1={samples} N2={lines} N3=1 NBB=0 NLB=0 INTFMT='HIGH'"
    ).encode("ascii")
    label = fields.ljust(label_size, b" ")
    line = np.full(samples, value, dtype=">i2").tobytes()
    return label + line * lines


def write_tar(path: Path, members: Iterable[tuple[str, bytes]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(path, mode="w:gz") as archive:
        for name, data in members:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mtime = 0
            info.mode = 0o644
            archive.addfile(info, io.BytesIO(data))
