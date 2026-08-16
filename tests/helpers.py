"""Synthetic PDS/VICAR fixture builders."""

from __future__ import annotations

import io
import tarfile
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from voyager_flyby import config


def make_vicar(
    image: np.ndarray,
    *,
    prefix_bytes: int = 0,
    extra_record_bytes: int = 0,
) -> bytes:
    """Build a small, valid, little-endian HALF/BSQ VICAR file."""
    image = np.asarray(image, dtype=np.int16)
    lines, samples = image.shape
    sample_bytes = samples * 2
    record_size = prefix_bytes + sample_bytes + extra_record_bytes
    label_size = record_size
    header = (
        f"LBLSIZE={label_size} FORMAT='HALF' TYPE='IMAGE' "
        f"RECSIZE={record_size} ORG='BSQ' NL={lines} NS={samples} NB=1 "
        f"NBB={prefix_bytes} NLB=0 INTFMT='LOW' REALFMT='VAX' "
    ).encode("ascii")
    if len(header) > label_size:
        multiple = (len(header) + record_size - 1) // record_size
        label_size = multiple * record_size
        header = (
            f"LBLSIZE={label_size} FORMAT='HALF' TYPE='IMAGE' "
            f"RECSIZE={record_size} ORG='BSQ' NL={lines} NS={samples} NB=1 "
            f"NBB={prefix_bytes} NLB=0 INTFMT='LOW' REALFMT='VAX' "
        ).encode("ascii")
    label = header.ljust(label_size, b" ")
    records: list[bytes] = []
    for row in image:
        records.append(
            b"\x00" * prefix_bytes
            + row.astype("<i2", copy=False).tobytes()
            + b"\x00" * extra_record_bytes
        )
    return label + b"".join(records)


def make_label(
    product_id: str | None,
    *,
    instrument_name: str | None = config.INSTRUMENT_NA,
    target_name: str | None = "SATURN",
    image_time: str | None = "1980-11-01T00:00:00Z",
    claimed_shape: tuple[int, int] = (1000, 1000),
) -> bytes:
    """Build a representative PDS label."""
    lines = ["PDS_VERSION_ID = PDS3"]
    if product_id is not None:
        lines.append(f'PRODUCT_ID = "{product_id}"')
    lines.extend(
        [
            f'IMAGE_ID = "{product_id or "MISSING"}"',
            f'TARGET_NAME = "{target_name}"'
            if target_name is not None
            else 'TARGET_NAME = "NULL"',
        ]
    )
    if instrument_name is not None:
        lines.append(f'INSTRUMENT_NAME = "{instrument_name}"')
    lines.extend(
        [
            'FILTER_NAME = "CLEAR"',
            f'IMAGE_TIME = "{image_time}"'
            if image_time is not None
            else 'IMAGE_TIME = "UNK"',
            "EXPOSURE_DURATION = 1.5",
            'SCAN_MODE_ID = "3:1"',
            'GAIN_MODE_ID = "LOW"',
            'EDIT_MODE_ID = "1:1"',
            f"LINES = {claimed_shape[0]}",
            f"LINE_SAMPLES = {claimed_shape[1]}",
            "END",
        ]
    )
    return ("\n".join(lines) + "\n").encode()


def add_tar_bytes(
    archive: tarfile.TarFile,
    name: str,
    content: bytes,
) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(content)
    info.mtime = int(datetime(1980, 1, 1, tzinfo=UTC).timestamp())
    archive.addfile(info, io.BytesIO(content))


def build_mini_volume(destination: Path) -> None:
    """Create the committed ingest smoke-test volume."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    full = np.zeros((1000, 1000), dtype=np.int16)
    full[450:550, 450:550] = 100
    half = np.arange(800 * 800, dtype=np.int32).reshape(800, 800) % 255
    products = [
        ("FULL_A_GEOMED", full, {}),
        ("FULL_B_GEOMED", full + 2, {"image_time": "1980-11-02T00:00:00Z"}),
        ("UNKNOWN_TIME_GEOMED", full + 3, {"image_time": None}),
        (
            "HALF_GEOMED",
            half,
            {"target_name": "IAPETUS", "claimed_shape": (1000, 1000)},
        ),
    ]
    with tarfile.open(destination, "w:gz") as archive:
        for product_id, image, label_options in products:
            directory = f"VGISS_TEST/DATA/{product_id[:4]}XX"
            add_tar_bytes(
                archive,
                f"{directory}/{product_id}.LBL",
                make_label(product_id, **label_options),
            )
            add_tar_bytes(
                archive,
                f"{directory}/{product_id}.IMG",
                make_vicar(image),
            )
        non_iss = "NON_ISS_GEOMED"
        add_tar_bytes(
            archive,
            f"VGISS_TEST/DATA/NONXX/{non_iss}.LBL",
            make_label(non_iss, instrument_name="INFRARED SPECTROMETER"),
        )
        add_tar_bytes(
            archive,
            f"VGISS_TEST/DATA/NONXX/{non_iss}.IMG",
            make_vicar(np.zeros((10, 10), dtype=np.int16)),
        )
        add_tar_bytes(
            archive,
            "VGISS_TEST/BROWSE/C123XX/BROWSE_GEOMED.LBL",
            b"PDS_VERSION_ID = PDS3\nDOCUMENT_NAME = PREVIEW\nEND\n",
        )


def build_single_product_volume(
    destination: Path,
    *,
    product_id: str = "SINGLE_GEOMED",
    label: bytes | None = None,
    image: bytes | None = None,
) -> None:
    """Build a one-product archive for failure-path tests."""
    with tarfile.open(destination, "w:gz") as archive:
        directory = "VGISS_TEST/DATA/SINGXX"
        add_tar_bytes(
            archive,
            f"{directory}/{product_id}.LBL",
            label if label is not None else make_label(product_id),
        )
        if image is not None:
            add_tar_bytes(
                archive,
                f"{directory}/{product_id}.IMG",
                image,
            )
