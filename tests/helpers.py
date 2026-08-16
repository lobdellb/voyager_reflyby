"""Small binary and database builders used by tests."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import numpy as np
from numpy.typing import NDArray


def make_vicar(
    array: NDArray[Any],
    *,
    label_size: int = 512,
    record_padding: int = 0,
    nbb: int = 0,
    intfmt: str = "LOW",
) -> bytes:
    """Encode a 2-D integer array as the VICAR subset used by fixtures."""

    image = np.asarray(array)
    if image.ndim != 2:
        raise ValueError("test VICAR images must be two-dimensional")
    if image.dtype.itemsize == 1:
        sample_format = "BYTE"
        stored_dtype = np.dtype("u1")
        format_fragment = ""
    elif image.dtype.itemsize == 2:
        sample_format = "HALF"
        stored_dtype = np.dtype("<i2" if intfmt == "LOW" else ">i2")
        format_fragment = f" INTFMT='{intfmt}'"
    else:
        raise ValueError(f"unsupported test dtype {image.dtype}")

    lines, samples = image.shape
    record_size = nbb + samples * stored_dtype.itemsize + record_padding
    header_text = (
        f"LBLSIZE={label_size} FORMAT='{sample_format}' TYPE='IMAGE' "
        f"RECSIZE={record_size} ORG='BSQ' NL={lines} NS={samples} NB=1 "
        f"NBB={nbb} NLB=0{format_fragment}"
    )
    header = header_text.encode("ascii").ljust(label_size, b" ")
    records = []
    for row in image:
        records.append(
            b"\0" * nbb
            + np.asarray(row, dtype=stored_dtype).tobytes()
            + b"\0" * record_padding
        )
    return header + b"".join(records)


def make_pvl_label(
    *,
    product_id: str,
    instrument_name: str,
    target_name: str | None = "SATURN",
    image_time: str | None = "1980-11-12T12:00:00",
    lines: int = 1000,
    samples: int = 1000,
    extras: Iterable[str] = (),
) -> str:
    values = [
        "PDS_VERSION_ID = PDS3",
        f'PRODUCT_ID = "{product_id}"',
        f'INSTRUMENT_NAME = "{instrument_name}"',
    ]
    if target_name is not None:
        values.append(f'TARGET_NAME = "{target_name}"')
    if image_time is not None:
        values.append(f'IMAGE_TIME = "{image_time}"')
    values.extend(
        [
            'IMAGE_ID = "TEST"',
            'FILTER_NAME = "CLEAR"',
            "EXPOSURE_DURATION = 1.5 <SECOND>",
            'SCAN_MODE_ID = "1:1"',
            'GAIN_MODE_ID = "LOW"',
            'EDIT_MODE_ID = "1:1"',
            "OBJECT = IMAGE",
            f"  LINES = {lines}",
            f"  LINE_SAMPLES = {samples}",
            "END_OBJECT = IMAGE",
        ]
    )
    values.extend(extras)
    values.append("END")
    return "\n".join(values)
