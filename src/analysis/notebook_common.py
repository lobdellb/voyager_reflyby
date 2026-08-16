"""Shared read-only helpers for the diagnostic Marimo notebooks."""

from __future__ import annotations

import json
import pickle
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.figure import Figure

from voyager_flyby import config, db


def rows(sql: str, parameters: Sequence[Any] = ()) -> list[dict[str, Any]]:
    """Run a read-only query, returning no rows when the DB/table is absent."""
    database = Path(config.DB_PATH)
    if not database.is_file():
        return []
    connection = db.connect_readonly(database)
    try:
        return [dict(row) for row in connection.execute(sql, parameters)]
    except db.sqlite3.OperationalError:
        return []
    finally:
        connection.close()


def table_exists(table: str) -> bool:
    return bool(
        rows(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            (table,),
        )
    )


def load_image(product_id: str) -> np.ndarray | None:
    path = Path(config.IMAGES_DIR) / f"{product_id}.pkl"
    try:
        with path.open("rb") as stream:
            value = pickle.load(stream)
    except (OSError, EOFError, pickle.UnpicklingError):
        return None
    return value if isinstance(value, np.ndarray) else None


def thumbnail_grid(
    records: Iterable[dict[str, Any]],
    *,
    title: Callable[[dict[str, Any]], str] | None = None,
    transform: Callable[[np.ndarray, dict[str, Any]], np.ndarray] | None = None,
    point: Callable[[dict[str, Any]], tuple[float, float] | None] | None = None,
    columns: int = 4,
) -> Figure:
    """Render image records as a compact diagnostic grid."""
    selected = list(records)
    count = max(1, len(selected))
    grid_rows = (count + columns - 1) // columns
    figure, axes = plt.subplots(
        grid_rows,
        columns,
        figsize=(3 * columns, 3 * grid_rows),
        squeeze=False,
    )
    for axis in axes.flat:
        axis.axis("off")
    if not selected:
        axes[0, 0].text(0.5, 0.5, "No images", ha="center", va="center")
        return figure
    for axis, record in zip(axes.flat, selected, strict=False):
        image = load_image(record["product_id"])
        if image is None:
            axis.text(0.5, 0.5, "Missing pickle", ha="center", va="center")
        else:
            shown = transform(image, record) if transform else image
            axis.imshow(shown, cmap="gray", origin="upper")
            marker = point(record) if point else None
            if marker is not None:
                row, column = marker
                axis.scatter([column], [row], c="red", s=30, marker="+")
        axis.set_title(
            title(record) if title else record["product_id"],
            fontsize=8,
        )
    figure.tight_layout()
    return figure


def pds_dimensions(pvl_json: str) -> tuple[Any, Any]:
    try:
        label = json.loads(pvl_json)
    except (TypeError, json.JSONDecodeError):
        return None, None
    return label.get("LINES"), label.get("LINE_SAMPLES")


def empty_figure(message: str) -> Figure:
    figure, axis = plt.subplots(figsize=(8, 3))
    axis.axis("off")
    axis.text(0.5, 0.5, message, ha="center", va="center")
    return figure
