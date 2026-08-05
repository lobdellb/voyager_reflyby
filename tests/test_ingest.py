from __future__ import annotations

import io
import json
import pickle
import shutil
import tarfile
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest

from voyager_flyby import db
from voyager_flyby.stages import ingest

FIXTURE = Path(__file__).parent / "fixtures" / "ingest" / "mini_volume.tar.gz"
EXPECTED_PRODUCTS = (
    "C1000001_GEOMED",
    "C1000002_GEOMED",
    "C2783018_GEOMED",
    "C3497646_GEOMED",
)


def _workspace(tmp_path: Path) -> tuple[Path, Path, object]:
    sources = tmp_path / "sources"
    sources.mkdir()
    shutil.copyfile(FIXTURE, sources / "volume.tar.gz")
    images = tmp_path / "images"
    connection = db.connect(tmp_path / "cache.sqlite")
    return sources, images, connection


def _rewrite_archive(
    source: Path,
    destination: Path,
    transform,
) -> None:
    with tarfile.open(source, "r:gz") as archive:
        entries = []
        for member in archive.getmembers():
            if not member.isfile():
                continue
            extracted = archive.extractfile(member)
            assert extracted is not None
            entries.append((member.name, extracted.read()))

    transformed = transform(dict(entries))
    with tarfile.open(destination, "w:gz", format=tarfile.USTAR_FORMAT) as archive:
        for name, contents in sorted(transformed.items()):
            info = tarfile.TarInfo(name)
            info.size = len(contents)
            info.mtime = 0
            archive.addfile(info, io.BytesIO(contents))


def _single_broken_archive(tmp_path: Path, transform) -> tuple[Path, Path, object]:
    sources = tmp_path / "sources"
    sources.mkdir()
    _rewrite_archive(FIXTURE, sources / "broken.tar.gz", transform)
    return sources, tmp_path / "images", db.connect(tmp_path / "cache.sqlite")


def test_mini_volume_ingests_all_readable_iss_geomed_products(tmp_path: Path) -> None:
    sources, images, connection = _workspace(tmp_path)

    processed = ingest.run(
        source_files_dir=sources, images_dir=images, connection=connection
    )

    assert processed == EXPECTED_PRODUCTS
    rows = connection.execute(
        "SELECT * FROM image_metadata ORDER BY product_id"
    ).fetchall()
    assert tuple(row["product_id"] for row in rows) == EXPECTED_PRODUCTS
    assert ingest.eligible_product_ids(connection) == EXPECTED_PRODUCTS
    assert {row["instrument_name"] for row in rows} == {
        "IMAGING SCIENCE SUBSYSTEM - NARROW ANGLE",
        "IMAGING SCIENCE SUBSYSTEM - WIDE ANGLE",
    }
    assert (
        connection.execute(
            "SELECT 1 FROM image_metadata WHERE product_id = 'C2000001_GEOMED'"
        ).fetchone()
        is None
    )
    assert (
        connection.execute(
            "SELECT 1 FROM image_metadata WHERE product_id = 'C1000003_RAW'"
        ).fetchone()
        is None
    )
    assert connection.execute("SELECT COUNT(*) FROM image_metadata").fetchone()[0] == 4

    ordinary = next(row for row in rows if row["product_id"] == "C1000001_GEOMED")
    assert json.loads(ordinary["pvl_json"])["PRODUCT_ID"] == ("C1000001_GEOMED.IMG")
    assert ordinary["image_id"] == "C1000001"
    assert ordinary["target_name"] == "SATURN"
    assert ordinary["filter_name"] == "CLEAR"
    assert ordinary["image_time"] == datetime(1980, 11, 10, tzinfo=UTC)
    assert ordinary["exposure_duration"] == pytest.approx(0.96)
    assert ordinary["scan_mode_id"] == "3:1"
    assert ordinary["gain_mode_id"] == "HIGH"
    assert ordinary["edit_mode_id"] == "1:1"
    for column in (
        "is_hand_flagged_bad",
        "is_saturn_target",
        "has_image_time",
        "is_expected_shape",
        "is_used",
    ):
        assert ordinary[column] is None

    unknown = next(row for row in rows if row["product_id"] == "C2783018_GEOMED")
    assert unknown["image_time"] is None
    unknown_pvl = json.loads(unknown["pvl_json"])
    assert unknown_pvl["PRODUCT_ID"] == "C2783018_GEOMED.IMG"
    assert unknown_pvl["IMAGE_TIME"] == "UNK"

    irregular = next(row for row in rows if row["product_id"] == "C3497646_GEOMED")
    assert (irregular["image_lines"], irregular["image_line_samples"]) == (800, 800)
    irregular_pvl = json.loads(irregular["pvl_json"])
    assert irregular_pvl["PRODUCT_ID"] == "C3497646_GEOMED.IMG"
    assert irregular_pvl["IMAGE"] == {
        "LINES": 1000,
        "LINE_SAMPLES": 1000,
    }

    for product_id in EXPECTED_PRODUCTS:
        path = ingest.image_path(product_id, images)
        assert path.read_bytes()[:2] == b"\x80\x05"
        with path.open("rb") as stream:
            image = pickle.load(stream)
        expected_shape = (800, 800) if product_id == "C3497646_GEOMED" else (1000, 1000)
        assert image.shape == expected_shape
        assert image.dtype == np.float32

    state = connection.execute(
        """
        SELECT product_id
        FROM pipeline_state
        WHERE stage = 'ingest'
        ORDER BY product_id
        """
    ).fetchall()
    assert tuple(row["product_id"] for row in state) == EXPECTED_PRODUCTS


def test_schema_matches_ingest_contract(tmp_path: Path) -> None:
    connection = db.connect(tmp_path / "cache.sqlite")
    ingest.setup_schema(connection)

    columns = connection.execute("PRAGMA table_info(image_metadata)").fetchall()
    assert tuple((row["name"], row["type"]) for row in columns) == (
        ("product_id", "TEXT"),
        ("image_id", "TEXT"),
        ("target_name", "TEXT"),
        ("instrument_name", "TEXT"),
        ("filter_name", "TEXT"),
        ("image_time", "TIMESTAMP"),
        ("exposure_duration", "REAL"),
        ("scan_mode_id", "TEXT"),
        ("gain_mode_id", "TEXT"),
        ("edit_mode_id", "TEXT"),
        ("pvl_json", "TEXT"),
        ("image_lines", "INTEGER"),
        ("image_line_samples", "INTEGER"),
        ("is_hand_flagged_bad", "INTEGER"),
        ("is_saturn_target", "INTEGER"),
        ("has_image_time", "INTEGER"),
        ("is_expected_shape", "INTEGER"),
        ("is_used", "INTEGER"),
    )


def test_restart_skips_complete_products_without_decoding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sources, images, connection = _workspace(tmp_path)
    assert (
        ingest.run(source_files_dir=sources, images_dir=images, connection=connection)
        == EXPECTED_PRODUCTS
    )

    def fail_if_decoded(_source):
        raise AssertionError("completed images should not be decoded")

    monkeypatch.setattr(ingest.vicar, "read_image", fail_if_decoded)
    assert (
        ingest.run(source_files_dir=sources, images_dir=images, connection=connection)
        == ()
    )


@pytest.mark.parametrize("replacement", [b'.img"', b'"'])
def test_product_id_img_suffix_is_optional_and_case_insensitive(
    tmp_path: Path, replacement: bytes
) -> None:
    def rewrite_product_id(entries):
        name = "VGISS_TEST/DATA/C10000XX/C1000001_GEOMED.LBL"
        entries[name] = entries[name].replace(b'.IMG"', replacement, 1)
        return entries

    sources, images, connection = _single_broken_archive(tmp_path, rewrite_product_id)

    assert (
        ingest.run(source_files_dir=sources, images_dir=images, connection=connection)
        == EXPECTED_PRODUCTS
    )
    row = connection.execute(
        "SELECT product_id, pvl_json FROM image_metadata WHERE product_id = ?",
        ("C1000001_GEOMED",),
    ).fetchone()
    assert row["product_id"] == "C1000001_GEOMED"
    expected_raw = (
        "C1000001_GEOMED.img" if replacement == b'.img"' else "C1000001_GEOMED"
    )
    assert json.loads(row["pvl_json"])["PRODUCT_ID"] == expected_raw


def test_missing_pickle_overrides_completion_and_redoes_only_that_product(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sources, images, connection = _workspace(tmp_path)
    ingest.run(source_files_dir=sources, images_dir=images, connection=connection)
    missing = ingest.image_path("C2783018_GEOMED", images)
    missing.unlink()
    decoded = []
    original = ingest.vicar.read_image

    def record_decode(source):
        decoded.append(source)
        return original(source)

    monkeypatch.setattr(ingest.vicar, "read_image", record_decode)
    assert ingest.run(
        source_files_dir=sources, images_dir=images, connection=connection
    ) == ("C2783018_GEOMED",)
    assert len(decoded) == 1
    assert missing.is_file()


@pytest.mark.parametrize("field", ["PRODUCT_ID", "INSTRUMENT_NAME"])
def test_missing_required_field_stops_ingest(tmp_path: Path, field: str) -> None:
    def remove_field(entries):
        name = "VGISS_TEST/DATA/C10000XX/C1000001_GEOMED.LBL"
        lines = entries[name].decode("ascii").splitlines()
        entries[name] = (
            "\n".join(line for line in lines if not line.startswith(f"{field} ="))
            + "\n"
        ).encode("ascii")
        return entries

    sources, images, connection = _single_broken_archive(tmp_path, remove_field)

    with pytest.raises(ingest.IngestError, match=f"required PVL field {field}"):
        ingest.run(source_files_dir=sources, images_dir=images, connection=connection)
    assert connection.execute("SELECT COUNT(*) FROM image_metadata").fetchone()[0] == 0


def test_unparseable_accepted_label_stops_ingest(tmp_path: Path) -> None:
    def break_label(entries):
        name = "VGISS_TEST/DATA/C10000XX/C1000001_GEOMED.LBL"
        entries[name] = b'PRODUCT_ID = "unterminated\nEND\n'
        return entries

    sources, images, connection = _single_broken_archive(tmp_path, break_label)
    with pytest.raises(ingest.IngestError, match="cannot parse label"):
        ingest.run(source_files_dir=sources, images_dir=images, connection=connection)


def test_corrupt_archive_stops_ingest(tmp_path: Path) -> None:
    sources = tmp_path / "sources"
    sources.mkdir()
    (sources / "corrupt.tar.gz").write_bytes(b"not a gzip-compressed tar archive")
    connection = db.connect(tmp_path / "cache.sqlite")

    with pytest.raises(ingest.IngestError, match="cannot read archive"):
        ingest.run(
            source_files_dir=sources,
            images_dir=tmp_path / "images",
            connection=connection,
        )


@pytest.mark.parametrize("failure", ["missing", "mismatched"])
def test_missing_or_mismatched_image_product_stops_ingest(
    tmp_path: Path, failure: str
) -> None:
    def damage(entries):
        image_name = "VGISS_TEST/DATA/C10000XX/C1000001_GEOMED.IMG"
        if failure == "missing":
            del entries[image_name]
        else:
            label_name = "VGISS_TEST/DATA/C10000XX/C1000001_GEOMED.LBL"
            entries[label_name] = entries[label_name].replace(
                b'C1000001_GEOMED.IMG"', b'C9999999_GEOMED.IMG"', 1
            )
        return entries

    sources, images, connection = _single_broken_archive(tmp_path, damage)
    message = "missing matching" if failure == "missing" else "does not match"
    with pytest.raises(ingest.IngestError, match=message):
        ingest.run(source_files_dir=sources, images_dir=images, connection=connection)


def test_canonical_product_id_still_rejects_duplicate_labels(tmp_path: Path) -> None:
    def duplicate_label(entries):
        original = "VGISS_TEST/DATA/C10000XX/C1000001_GEOMED.LBL"
        duplicate = "VGISS_TEST/DATA/DUPLICATE/C1000001_GEOMED.LBL"
        entries[duplicate] = entries[original]
        return entries

    sources, images, connection = _single_broken_archive(tmp_path, duplicate_label)
    with pytest.raises(ingest.IngestError, match="duplicate PRODUCT_ID"):
        ingest.run(source_files_dir=sources, images_dir=images, connection=connection)


@pytest.mark.parametrize("product_id", ["", "../escape", "nested/escape"])
def test_image_path_keeps_product_id_filename_safety(
    tmp_path: Path, product_id: str
) -> None:
    with pytest.raises(ingest.IngestError, match="unsafe PRODUCT_ID"):
        ingest.image_path(product_id, tmp_path)


def test_vicar_truncation_stops_ingest_without_completion(tmp_path: Path) -> None:
    def truncate(entries):
        name = "VGISS_TEST/DATA/C10000XX/C1000001_GEOMED.IMG"
        entries[name] = entries[name][:-1]
        return entries

    sources, images, connection = _single_broken_archive(tmp_path, truncate)
    with pytest.raises(ingest.IngestError, match="truncated VICAR image"):
        ingest.run(source_files_dir=sources, images_dir=images, connection=connection)
    assert not ingest.image_path("C1000001_GEOMED", images).exists()
    assert (
        connection.execute(
            "SELECT 1 FROM pipeline_state WHERE stage = 'ingest'"
        ).fetchone()
        is None
    )


def test_orphan_pickle_after_transaction_failure_is_safe_to_recover(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sources, images, connection = _workspace(tmp_path)
    original = ingest.db.record_completion
    calls = 0

    def fail_once(conn, stage, product_id):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("simulated interruption after pickle replacement")
        return original(conn, stage, product_id)

    monkeypatch.setattr(ingest.db, "record_completion", fail_once)
    with pytest.raises(RuntimeError, match="simulated interruption"):
        ingest.run(source_files_dir=sources, images_dir=images, connection=connection)

    orphan = ingest.image_path(EXPECTED_PRODUCTS[0], images)
    assert orphan.is_file()
    assert connection.execute("SELECT COUNT(*) FROM image_metadata").fetchone()[0] == 0
    assert list(images.glob("*.tmp")) == []

    monkeypatch.setattr(ingest.db, "record_completion", original)
    assert (
        ingest.run(source_files_dir=sources, images_dir=images, connection=connection)
        == EXPECTED_PRODUCTS
    )
    with orphan.open("rb") as stream:
        assert pickle.load(stream).dtype == np.float32


def test_impossible_decoder_dtype_stops_before_artifact_or_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sources, images, connection = _workspace(tmp_path)
    monkeypatch.setattr(
        ingest.vicar,
        "read_image",
        lambda _source: np.zeros((2, 2), dtype=np.float64),
    )
    with pytest.raises(ingest.IngestError, match="impossible dtype"):
        ingest.run(source_files_dir=sources, images_dir=images, connection=connection)
    assert list(images.glob("*.pkl")) == []


def test_atomic_replace_failure_cleans_temporary_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sources, images, connection = _workspace(tmp_path)

    def fail_replace(_source, _destination):
        raise OSError("simulated atomic replacement failure")

    monkeypatch.setattr(ingest.os, "replace", fail_replace)
    with pytest.raises(
        ingest.IngestError, match="simulated atomic replacement failure"
    ):
        ingest.run(source_files_dir=sources, images_dir=images, connection=connection)
    assert list(images.iterdir()) == []
    assert connection.execute("SELECT COUNT(*) FROM image_metadata").fetchone()[0] == 0
