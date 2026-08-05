"""Marimo diagnostics for center-of-gravity positions and raw quality metrics."""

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
        "# Center-of-gravity diagnostics\n\n"
        "Inspect centroid positions over the image timeline, raw spread and edge "
        "metrics, and deterministic frames with centroid overlays."
    )
    mo.md(_intro)
    return


@app.cell
def _():
    from contextlib import closing
    from datetime import UTC

    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt
    import numpy as np

    from voyager_flyby import config
    from voyager_flyby.db import connect
    from voyager_flyby.diagnostics.cog import cog_timeline, sample_cog_thumbnails

    return (
        UTC,
        closing,
        cog_timeline,
        config,
        connect,
        mdates,
        np,
        plt,
        sample_cog_thumbnails,
    )


@app.cell
def _(closing, cog_timeline, config, connect, sample_cog_thumbnails):
    with closing(connect()) as _connection:
        timeline_data = cog_timeline(_connection)
        thumbnail_data = sample_cog_thumbnails(
            _connection,
            images_dir=config.IMAGES_DIR,
            limit=16,
        )
    return thumbnail_data, timeline_data


@app.cell
def _(UTC, mdates, mo, plt, timeline_data):
    _items = [mo.md("## Centroid positions colored by image time")]
    if timeline_data.message:
        _items.append(mo.callout(timeline_data.message, kind="warn"))
    if timeline_data.rows:
        _figure, _axis = plt.subplots(figsize=(7, 7), layout="constrained")
        _time_values = mdates.date2num([row.image_time for row in timeline_data.rows])
        _points = _axis.scatter(
            [row.cog_col for row in timeline_data.rows],
            [row.cog_row for row in timeline_data.rows],
            c=_time_values,
            cmap="viridis",
            s=12,
        )
        _axis.set_xlabel("cog_col (px)")
        _axis.set_ylabel("cog_row (px)")
        _axis.invert_yaxis()
        _colorbar = _figure.colorbar(_points, ax=_axis)
        _colorbar.set_label("UTC image time")
        _colorbar.ax.yaxis.set_major_formatter(mdates.DateFormatter("%Y-%m-%d", tz=UTC))
        _items.append(_figure)
    elif not timeline_data.message:
        _items.append(mo.callout("No centroid positions are available.", kind="warn"))
    mo.vstack(_items)
    return


@app.cell
def _(mo, plt, timeline_data):
    _items = [mo.md("## Centroid timelines")]
    if timeline_data.rows:
        _times = [row.image_time for row in timeline_data.rows]
        _figure, (_row_axis, _col_axis) = plt.subplots(
            2,
            1,
            figsize=(11, 7),
            sharex=True,
            layout="constrained",
        )
        _row_axis.scatter(_times, [row.cog_row for row in timeline_data.rows], s=8)
        _row_axis.set_ylabel("cog_row (px)")
        _col_axis.scatter(_times, [row.cog_col for row in timeline_data.rows], s=8)
        _col_axis.set_ylabel("cog_col (px)")
        _col_axis.set_xlabel("UTC image time")
        _items.append(_figure)
    else:
        _items.append(mo.callout("No centroid timeline is available.", kind="warn"))
    mo.vstack(_items)
    return


@app.cell
def _(mo, plt, timeline_data):
    _items = [mo.md("## Raw spread and edge-distance timelines")]
    if timeline_data.rows:
        _times = [row.image_time for row in timeline_data.rows]
        _figure, (_spread_axis, _edge_axis) = plt.subplots(
            2,
            1,
            figsize=(11, 7),
            sharex=True,
            layout="constrained",
        )
        _spread_axis.scatter(
            _times,
            [row.cog_spread_px for row in timeline_data.rows],
            s=8,
        )
        _spread_axis.set_ylabel("cog_spread_px")
        _edge_axis.scatter(
            _times,
            [row.cog_edge_dist_px for row in timeline_data.rows],
            s=8,
        )
        _edge_axis.set_ylabel("cog_edge_dist_px")
        _edge_axis.set_xlabel("UTC image time")
        _items.append(_figure)
    else:
        _items.append(mo.callout("No raw CoG timeline is available.", kind="warn"))
    mo.vstack(_items)
    return


@app.cell
def _(mo, np, plt, thumbnail_data):
    _items = [mo.md("## Frames sampled across the timeline")]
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
            layout="constrained",
        )
        for _axis, _thumbnail in zip(
            np.asarray(_axes).ravel(), thumbnail_data.rows, strict=False
        ):
            _point = _thumbnail.point
            if _thumbnail.image is not None:
                _axis.imshow(_thumbnail.image, cmap="gray")
                _axis.scatter(
                    [_point.cog_col],
                    [_point.cog_row],
                    c="red",
                    marker="+",
                    s=80,
                )
            else:
                _axis.text(
                    0.5,
                    0.5,
                    _thumbnail.load_error or "image unavailable",
                    ha="center",
                    va="center",
                    wrap=True,
                )
            _axis.set_title(_point.product_id, fontsize=8)
            _axis.axis("off")
        for _axis in np.asarray(_axes).ravel()[len(thumbnail_data.rows) :]:
            _axis.axis("off")
        _items.append(_figure)
    elif not thumbnail_data.message:
        _items.append(mo.callout("No CoG thumbnails are available.", kind="warn"))
    mo.vstack(_items)
    return


if __name__ == "__main__":
    app.run()
