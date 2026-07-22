import re
from typing import Any, BinaryIO, Dict

import numpy as np


def parse_vicar_label(lbl_text: str) -> Dict[str, Any]:
    """
    Parses VICAR label string into key-value pairs.
    Values can be single-quoted strings or numbers.
    """
    # Key-value pattern: KEY='STRING_VAL' or KEY=123
    pattern = r"(\w+)\s*=\s*(?:'([^']*)'|([\d.+\-eE]+))"
    matches = re.findall(pattern, lbl_text)
    meta = {}
    for key, val_str, num_str in matches:
        if val_str:
            meta[key] = val_str
        elif num_str:
            if "." in num_str or "e" in num_str.lower():
                meta[key] = float(num_str)
            else:
                meta[key] = int(num_str)
    return meta


def decode_vicar(f: BinaryIO) -> np.ndarray:
    """
    Decodes VICAR image data from a binary file-like stream.
    Returns a numpy array of shape (1000, 1000) and dtype float32.
    """
    # 1. Read first 100 bytes to locate LBLSIZE
    start_bytes = f.read(100)
    start_str = start_bytes.decode("ascii", errors="ignore")

    lblsize_match = re.search(r"LBLSIZE\s*=\s*(\d+)", start_str)
    if not lblsize_match:
        raise ValueError("Could not find LBLSIZE in VICAR header")

    lblsize = int(lblsize_match.group(1))

    # 2. Read the entire label block
    f.seek(0)
    lbl_bytes = f.read(lblsize)
    lbl_text = lbl_bytes.decode("ascii", errors="ignore")

    meta = parse_vicar_label(lbl_text)

    # Extract dimensions and formats (defaults if not present)
    nl = meta.get("NL", 1000)
    ns = meta.get("NS", 1000)
    nbb = meta.get("NBB", 0)
    vicar_format = meta.get("FORMAT", "BYTE").upper()

    # Map VICAR formats to numpy dtypes
    dtypes = {"BYTE": np.uint8, "HALF": np.int16, "FULL": np.int32, "REAL": np.float32}

    if vicar_format not in dtypes:
        raise ValueError(f"Unsupported VICAR format: {vicar_format}")

    dtype = dtypes[vicar_format]
    pixel_size = np.dtype(dtype).itemsize

    # 3. Read image data starting at lblsize
    f.seek(lblsize)

    if nbb == 0:
        # Read the raw pixel buffer directly
        raw_bytes = f.read(nl * ns * pixel_size)
        image_data = np.frombuffer(raw_bytes, dtype=dtype)
    else:
        # Read line-by-line, skipping the prefix nbb bytes on each line
        lines = []
        for _ in range(nl):
            # Skip line header prefix bytes
            f.read(nbb)
            # Read sample pixels for this line
            line_bytes = f.read(ns * pixel_size)
            lines.append(np.frombuffer(line_bytes, dtype=dtype))
        image_data = np.concatenate(lines)

    # Reshape and cast to float32
    image = image_data.reshape((nl, ns)).astype(np.float32)

    # Validate requirements: must be (1000, 1000)
    if image.shape != (1000, 1000):
        raise ValueError(f"Unexpected image shape: {image.shape}, expected (1000, 1000)")

    return image
