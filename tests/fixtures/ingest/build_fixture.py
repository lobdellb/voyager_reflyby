"""Build the deterministic compact ingest mini-volume used by tests."""

from __future__ import annotations

import gzip
import io
import tarfile
from pathlib import Path

import numpy as np

INSTRUMENT_NA = "IMAGING SCIENCE SUBSYSTEM - NARROW ANGLE"
INSTRUMENT_WA = "IMAGING SCIENCE SUBSYSTEM - WIDE ANGLE"


def vicar_bytes(shape: tuple[int, int], value: int) -> bytes:
    """Return a compressible, valid little-endian HALF VICAR image."""
    lines, samples = shape
    record_size = samples * 2
    label_size = record_size * 2
    header = (
        f"LBLSIZE={label_size} FORMAT='HALF' RECSIZE={record_size} "
        f"NL={lines} NS={samples} NB=1 NBB=0 NLB=0 INTFMT='LOW' "
    ).encode("ascii")
    pixels = np.full(shape, value, dtype="<i2")
    return header.ljust(label_size, b" ") + pixels.tobytes()


def label(
    product_id: str,
    *,
    instrument: str,
    target: str,
    image_time: str,
    lines_claim: int = 1000,
) -> bytes:
    """Return representative PDS3 PVL metadata for one product."""
    return (
        "PDS_VERSION_ID = PDS3\n"
        f'PRODUCT_ID = "{product_id}.IMG"\n'
        f'IMAGE_ID = "{product_id.removesuffix("_GEOMED")}"\n'
        f'INSTRUMENT_NAME = "{instrument}"\n'
        f'TARGET_NAME = "{target}"\n'
        'FILTER_NAME = "CLEAR"\n'
        f"IMAGE_TIME = {image_time}\n"
        "EXPOSURE_DURATION = 0.960000 <SECONDS>\n"
        'SCAN_MODE_ID = "3:1"\n'
        'GAIN_MODE_ID = "HIGH"\n'
        'EDIT_MODE_ID = "1:1"\n'
        "OBJECT = IMAGE\n"
        f"  LINES = {lines_claim}\n"
        f"  LINE_SAMPLES = {lines_claim}\n"
        "END_OBJECT = IMAGE\n"
        "END\n"
    ).encode("ascii")


def build(path: Path) -> None:
    entries = {
        "VGISS_TEST/BROWSE/C1000001_GEOMED.LBL": (
            b"PDS_VERSION_ID = PDS3\nDOCUMENT_NAME =\nEND\n"
        ),
        "VGISS_TEST/DATA/C10000XX/C1000001_GEOMED.IMG": vicar_bytes((1000, 1000), 1),
        "VGISS_TEST/DATA/C10000XX/C1000001_GEOMED.LBL": label(
            "C1000001_GEOMED",
            instrument=INSTRUMENT_NA,
            target="SATURN",
            image_time="1980-11-10T00:00:00Z",
        ),
        "VGISS_TEST/DATA/C10000XX/C1000002_GEOMED.IMG": vicar_bytes((1000, 1000), 2),
        "VGISS_TEST/DATA/C10000XX/C1000002_GEOMED.LBL": label(
            "C1000002_GEOMED",
            instrument=INSTRUMENT_WA,
            target="SATURN",
            image_time='"1980-11-11T00:00:00Z"',
        ),
        "VGISS_TEST/DATA/C10000XX/C1000003_RAW.IMG": vicar_bytes((8, 8), 3),
        "VGISS_TEST/DATA/C10000XX/C1000003_RAW.LBL": label(
            "C1000003_RAW",
            instrument=INSTRUMENT_NA,
            target="SATURN",
            image_time="1980-11-12T00:00:00Z",
        ),
        "VGISS_TEST/DATA/C20000XX/C2000001_GEOMED.IMG": vicar_bytes((8, 8), 4),
        "VGISS_TEST/DATA/C20000XX/C2000001_GEOMED.LBL": label(
            "C2000001_GEOMED",
            instrument="INFRARED INTERFEROMETER SPECTROMETER",
            target="SATURN",
            image_time="1980-11-12T00:00:00Z",
        ),
        "VGISS_TEST/DATA/C27830XX/C2783018_GEOMED.IMG": vicar_bytes((1000, 1000), 5),
        "VGISS_TEST/DATA/C27830XX/C2783018_GEOMED.LBL": label(
            "C2783018_GEOMED",
            instrument=INSTRUMENT_WA,
            target="DARK",
            image_time='"UNK"',
        ),
        "VGISS_TEST/DATA/C34976XX/C3497646_GEOMED.IMG": vicar_bytes((800, 800), 6),
        "VGISS_TEST/DATA/C34976XX/C3497646_GEOMED.LBL": label(
            "C3497646_GEOMED",
            instrument=INSTRUMENT_NA,
            target="IAPETUS",
            image_time="1980-11-13T00:00:00Z",
            lines_claim=1000,
        ),
    }

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as raw_output:
        with gzip.GzipFile(
            fileobj=raw_output, mode="wb", filename="", mtime=0
        ) as zipped:
            with tarfile.open(
                fileobj=zipped, mode="w", format=tarfile.USTAR_FORMAT
            ) as archive:
                for name, contents in sorted(entries.items()):
                    info = tarfile.TarInfo(name)
                    info.size = len(contents)
                    info.mtime = 0
                    info.mode = 0o644
                    info.uid = 0
                    info.gid = 0
                    info.uname = ""
                    info.gname = ""
                    archive.addfile(info, io.BytesIO(contents))


if __name__ == "__main__":
    build(Path(__file__).with_name("mini_volume.tar.gz"))
