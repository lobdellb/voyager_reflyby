"""Marimo diagnostics for quality-control exclusions and timeline decisions."""

import marimo

__generated_with = "0.23.16"
app = marimo.App(width="medium")


@app.cell
def _():
    import marimo as mo

    return (mo,)


@app.cell
def _(mo):
    _intro = (
        "# Quality-control diagnostics\n\n"
        "Inspect individual and overlapping exclusion reasons, daily used versus\n"
        "unused decisions, and a deterministic sample of excluded frames."
    )
    mo.md(_intro)
    return


@app.cell
def _():
    from contextlib import closing

    import matplotlib.pyplot as plt
    import numpy as np

    from voyager_flyby import config
    from voyager_flyby.db import connect
    from voyager_flyby.diagnostics.qc import (
        exclusion_report,
        sample_excluded_thumbnails,
        usage_timeline,
    )

    return (
        closing,
        config,
        connect,
        exclusion_report,
        np,
        plt,
        sample_excluded_thumbnails,
        usage_timeline,
    )


@app.cell
def _(
    closing,
    config,
    connect,
    exclusion_report,
    sample_excluded_thumbnails,
    usage_timeline,
):
    with closing(connect()) as connection:
        exclusion_data = exclusion_report(connection)
        timeline_data = usage_timeline(connection)
        thumbnail_data = sample_excluded_thumbnails(
            connection,
            images_dir=config.IMAGES_DIR,
            limit=16,
            seed=0,
        )
    return exclusion_data, thumbnail_data, timeline_data


@app.cell
def _(exclusion_data, mo):
    _table_rows = [
        {"reason": count.label, "excluded images": count.count}
        for count in exclusion_data.counts
    ]
    _table_rows.append(
        {
            "reason": "multiple exclusion reasons",
            "excluded images": exclusion_data.overlapping_count,
        }
    )
    _items = [mo.md("## Exclusion reasons")]
    if exclusion_data.message:
        _items.append(mo.callout(exclusion_data.message, kind="warn"))
    if _table_rows:
        _items.append(mo.ui.table(_table_rows, selection=None))
    mo.vstack(_items)
    return


@app.cell
def _(mo, plt, timeline_data):
    _items = [mo.md("## Used and unused images per day")]
    if timeline_data.message:
        _items.append(mo.callout(timeline_data.message, kind="warn"))
    if timeline_data.rows:
        _days = [row.day for row in timeline_data.rows]
        _used = [row.used for row in timeline_data.rows]
        _unused = [row.unused for row in timeline_data.rows]
        _figure, _axis = plt.subplots(figsize=(10, 4))
        _axis.bar(_days, _used, label="used")
        _axis.bar(_days, _unused, bottom=_used, label="unused")
        _axis.set_ylabel("images")
        _axis.legend()
        _figure.autofmt_xdate()
        _items.append(_figure)
    elif not timeline_data.message:
        _items.append(mo.callout("No dated QC decisions are available.", kind="warn"))
    mo.vstack(_items)
    return


@app.cell
def _(mo, np, plt, thumbnail_data):
    _items = [mo.md("## Deterministic sample of excluded images")]
    if thumbnail_data.message:
        _items.append(mo.callout(thumbnail_data.message, kind="warn"))
    if thumbnail_data.rows:
        _column_count = 4
        _row_count = (len(thumbnail_data.rows) + _column_count - 1) // _column_count
        _figure, _axes = plt.subplots(
            _row_count,
            _column_count,
            figsize=(12, 3 * _row_count),
            squeeze=False,
        )
        for _axis, _thumbnail in zip(
            np.asarray(_axes).ravel(), thumbnail_data.rows, strict=False
        ):
            if _thumbnail.image is not None:
                _axis.imshow(_thumbnail.image, cmap="gray")
            else:
                _axis.text(0.5, 0.5, "image unavailable", ha="center", va="center")
            _axis.set_title(
                f"{_thumbnail.product_id}\n{', '.join(_thumbnail.reasons)}",
                fontsize=8,
            )
            _axis.axis("off")
        for _axis in np.asarray(_axes).ravel()[len(thumbnail_data.rows) :]:
            _axis.axis("off")
        _figure.tight_layout()
        _items.append(_figure)
    elif not thumbnail_data.message:
        _items.append(mo.callout("No excluded images are available.", kind="warn"))
    mo.vstack(_items)
    return


if __name__ == "__main__":
    app.run()
