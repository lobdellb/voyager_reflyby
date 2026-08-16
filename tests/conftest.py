from __future__ import annotations

import io
import tarfile
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest

from voyager_flyby import config


@pytest.fixture
def isolated_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    source = tmp_path / "source_files"
    images = tmp_path / "cache" / "images"
    external = tmp_path / "external"
    bad_images = tmp_path / "inputs" / "bad.json"
    source.mkdir()
    bad_images.parent.mkdir()
    bad_images.write_text("[]", encoding="utf-8")
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "cache" / "state.sqlite"))
    monkeypatch.setattr(config, "SOURCE_FILES_DIR", str(source))
    monkeypatch.setattr(config, "IMAGES_DIR", str(images))
    monkeypatch.setattr(config, "EXTERNAL_DIR", str(external))
    monkeypatch.setattr(config, "SATURN_BAD_IMAGES_JSON", str(bad_images))
    return tmp_path


def vicar_bytes(
    shape: tuple[int, int],
    *,
    values: np.ndarray | None = None,
    advertised_bytes: int | None = None,
) -> bytes:
    lines, samples = shape
    lblsize = 512
    recsize = samples * 2
    header = (
        f"LBLSIZE={lblsize} FORMAT='HALF' TYPE='IMAGE' "
        f"RECSIZE={recsize} ORG='BSQ' NL={lines} NS={samples} "
        "NB=1 NBB=0 INTFMT='LOW' "
    ).encode()
    header = header + b" " * (lblsize - len(header))
    array = (
        np.zeros(shape, dtype="<i2")
        if values is None
        else np.asarray(values, dtype="<i2").reshape(shape)
    )
    payload = header + array.tobytes()
    if advertised_bytes is not None:
        payload = payload[:advertised_bytes]
    return payload


def pds_label(
    product_id: str,
    *,
    instrument: str | None = config.INSTRUMENT_NA,
    target: str | None = "SATURN",
    image_time: str | None = "1980-11-01T00:00:00",
    lines: int = 1000,
    samples: int = 1000,
) -> bytes:
    fields = [
        "PDS_VERSION_ID = PDS3",
        f'PRODUCT_ID = "{product_id}"',
    ]
    if instrument is not None:
        fields.append(f'INSTRUMENT_NAME = "{instrument}"')
    if target is not None:
        fields.append(f'TARGET_NAME = "{target}"')
    if image_time is not None:
        fields.append(f'IMAGE_TIME = "{image_time}"')
    fields.extend(
        [
            'IMAGE_ID = "TEST"',
            'FILTER_NAME = "CLEAR"',
            "EXPOSURE_DURATION = 1.5 <SECOND>",
            'SCAN_MODE_ID = "3:1"',
            'GAIN_MODE_ID = "LOW"',
            'EDIT_MODE_ID = "1:1"',
            "OBJECT = IMAGE",
            f"  LINES = {lines}",
            f"  LINE_SAMPLES = {samples}",
            "END_OBJECT = IMAGE",
            "END",
        ]
    )
    return ("\n".join(fields) + "\n").encode()


def add_tar_bytes(archive: tarfile.TarFile, name: str, content: bytes) -> None:
    member = tarfile.TarInfo(name)
    member.size = len(content)
    member.mtime = 0
    archive.addfile(member, io.BytesIO(content))


def make_mini_archive(path: Path) -> None:
    volume = "MINI"
    with tarfile.open(path, "w:gz") as archive:
        products = [
            (
                "GOOD_GEOMED.IMG",
                pds_label("GOOD_GEOMED.IMG"),
                vicar_bytes((1000, 1000)),
            ),
            (
                "UNTIMED_GEOMED.IMG",
                pds_label(
                    "UNTIMED_GEOMED.IMG",
                    target="DARK",
                    image_time="UNK",
                ),
                vicar_bytes((1000, 1000)),
            ),
            (
                "SMALL_GEOMED.IMG",
                pds_label(
                    "SMALL_GEOMED.IMG",
                    target="IAPETUS",
                    lines=1000,
                    samples=1000,
                ),
                vicar_bytes((800, 800)),
            ),
        ]
        for product_id, label, image in products:
            stem = product_id.removesuffix(".IMG")
            base = f"{volume}/DATA/TEST"
            add_tar_bytes(archive, f"{base}/{stem}.LBL", label)
            add_tar_bytes(archive, f"{base}/{stem}.IMG", image)

        add_tar_bytes(
            archive,
            f"{volume}/DATA/TEST/NONISS_GEOMED.LBL",
            pds_label(
                "NONISS_GEOMED.IMG",
                instrument="ULTRAVIOLET SPECTROMETER",
            ),
        )
        add_tar_bytes(
            archive,
            f"{volume}/BROWSE/TEST/PREVIEW_GEOMED.LBL",
            b"PDS_VERSION_ID = PDS3\nEND\n",
        )


def insert_metadata(
    connection,
    product_id: str,
    *,
    target: str | None = "SATURN",
    image_time: datetime | None = datetime(1980, 11, 1, tzinfo=UTC),
    shape: tuple[int, int] = (1000, 1000),
    instrument: str = config.INSTRUMENT_NA,
    used: int | None = None,
) -> None:
    from voyager_flyby.stages.ingest import setup

    setup(connection)
    connection.execute(
        """
        INSERT INTO image_metadata(
            product_id, target_name, instrument_name, image_time,
            pvl_json, image_lines, image_line_samples, is_used
        )
        VALUES (?, ?, ?, ?, '{}', ?, ?, ?)
        """,
        (
            product_id,
            target,
            instrument,
            image_time,
            shape[0],
            shape[1],
            used,
        ),
    )
    connection.commit()
