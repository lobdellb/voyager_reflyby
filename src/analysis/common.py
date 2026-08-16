"""Shared read-only helpers for Marimo stage diagnostics."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from PIL import Image, ImageDraw

from voyager_flyby import config
from voyager_flyby.export import rescale_to_uint8
from voyager_flyby.images import load_image


def open_readonly(
    db_path: Path = config.DB_PATH,
) -> sqlite3.Connection | None:
    if not Path(db_path).is_file():
        return None
    uri = f"file:{Path(db_path).resolve()}?mode=ro"
    connection = sqlite3.connect(
        uri,
        uri=True,
        detect_types=sqlite3.PARSE_DECLTYPES,
    )
    connection.row_factory = sqlite3.Row
    return connection


def table_exists(connection: sqlite3.Connection, table: str) -> bool:
    return (
        connection.execute(
            """
            SELECT 1 FROM sqlite_master
            WHERE type = 'table' AND name = ?
            """,
            (table,),
        ).fetchone()
        is not None
    )


def frame(
    connection: sqlite3.Connection,
    sql: str,
    params: Iterable[Any] = (),
) -> pd.DataFrame:
    return pd.read_sql_query(sql, connection, params=tuple(params))


def missing_stage(mo: Any, stage: str) -> Any:
    return mo.callout(
        mo.md(f"Run `uv run inv {stage}` to populate this diagnostic."),
        kind="warn",
    )


def thumbnail_grid(
    mo: Any,
    records: Iterable[Mapping[str, Any]],
    *,
    images_dir: Path = config.IMAGES_DIR,
    cog_overlay: bool = False,
    compare_raw: bool = False,
) -> Any:
    cards = []
    for record in records:
        product_id = str(record["product_id"])
        caption = str(record.get("caption", product_id))
        try:
            image = load_image(product_id, images_dir=images_dir)
            p01 = record.get("p01")
            p99 = record.get("p99")
            if p01 is None or p99 is None:
                p01, p99 = np.percentile(image, config.NORMALIZE_PERCENTILES)
            normalized = rescale_to_uint8(image, float(p01), float(p99))
            display = Image.fromarray(normalized, mode="L").convert("RGB")
            if cog_overlay and record.get("cog_row") is not None:
                draw = ImageDraw.Draw(display)
                row = float(record["cog_row"])
                col = float(record["cog_col"])
                radius = max(3, image.shape[0] // 100)
                draw.ellipse(
                    (col - radius, row - radius, col + radius, row + radius),
                    outline=(255, 64, 64),
                    width=max(1, radius // 2),
                )
            images = [mo.image(display, width=180)]
            if compare_raw:
                raw = Image.fromarray(
                    np.clip(image, 0, 255).astype(np.uint8),
                    mode="L",
                ).convert("RGB")
                images.insert(0, mo.image(raw, width=180))
            cards.append(
                mo.vstack(
                    [
                        mo.hstack(images, justify="start"),
                        mo.md(f"`{caption}`"),
                    ]
                )
            )
        except (OSError, ValueError, TypeError) as error:
            cards.append(mo.md(f"`{caption}` — unavailable: {error}"))
    rows = [
        mo.hstack(cards[index : index + 4], justify="start")
        for index in range(0, len(cards), 4)
    ]
    return mo.vstack(rows) if rows else mo.md("_No matching images._")
