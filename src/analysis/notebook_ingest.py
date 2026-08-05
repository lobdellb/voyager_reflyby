"""Marimo diagnostics for the ingest stage."""

import marimo

__generated_with = "0.14.17"
app = marimo.App(width="full")


@app.cell
def _():
    from contextlib import closing
    from dataclasses import asdict

    import marimo as mo
    import matplotlib.pyplot as plt

    from voyager_flyby import config
    from voyager_flyby.db import connect
    from voyager_flyby.diagnostics.ingest import load_ingest_diagnostics

    return asdict, closing, config, connect, load_ingest_diagnostics, mo, plt


@app.cell
def _(closing, config, connect, load_ingest_diagnostics):
    with closing(connect()) as connection:
        ingest_data = load_ingest_diagnostics(
            connection,
            images_dir=config.IMAGES_DIR,
        )
    return (ingest_data,)


@app.cell
def _(ingest_data, mo):
    mo.md(
        "# Ingest diagnostics\n\n"
        + (
            f"> **Not ready:** {ingest_data.message}"
            if ingest_data.message
            else "Metadata and cached-image diagnostics loaded successfully."
        )
    )
    return


@app.cell
def _(mo, plt):
    def category_count_figure(series):
        figure, axes = plt.subplots(1, 3, figsize=(18, 5), layout="constrained")
        for axis, (title, rows) in zip(
            axes,
            (
                ("Images by target", series[0]),
                ("Images by filter", series[1]),
                ("Images by instrument", series[2]),
            ),
            strict=True,
        ):
            labels = ["NULL" if row.value is None else row.value for row in rows]
            values = [row.image_count for row in rows]
            axis.bar(labels, values)
            axis.set_title(title)
            axis.set_ylabel("images")
            axis.tick_params(axis="x", labelrotation=75)
        return figure

    def thumbnail_figure(thumbnails, title):
        if not thumbnails:
            return mo.md(f"### {title}\n\nNo images are available for this view.")
        figure, axes = plt.subplots(4, 4, figsize=(12, 12), layout="constrained")
        flat_axes = axes.ravel()
        for axis in flat_axes:
            axis.axis("off")
        for axis, thumbnail in zip(flat_axes, thumbnails, strict=False):
            axis.set_title(thumbnail.product_id, fontsize=8)
            if thumbnail.image is None:
                axis.text(
                    0.5,
                    0.5,
                    thumbnail.error or "image unavailable",
                    ha="center",
                    va="center",
                    wrap=True,
                    fontsize=7,
                )
            else:
                axis.imshow(thumbnail.image, cmap="gray")
            axis.axis("off")
        figure.suptitle(title)
        return figure

    return category_count_figure, thumbnail_figure


@app.cell
def _(category_count_figure, ingest_data, mo):
    if ingest_data.target_counts:
        _count_view = category_count_figure(
            (
                ingest_data.target_counts,
                ingest_data.filter_counts,
                ingest_data.instrument_counts,
            )
        )
    else:
        _count_view = mo.md("No categorical metadata counts are available.")
    mo.vstack([_count_view])
    return


@app.cell
def _(asdict, ingest_data, mo):
    mo.vstack(
        [
            mo.md("## NULL counts by metadata column"),
            mo.ui.table([asdict(row) for row in ingest_data.null_counts]),
        ]
    )
    return


@app.cell
def _(asdict, ingest_data, mo):
    mo.vstack(
        [
            mo.md("## Decoded shapes"),
            mo.ui.table([asdict(row) for row in ingest_data.shape_counts]),
            mo.md(
                "## Unexpected decoded shapes and PDS-label dimensions\n\n"
                "The decoded dimensions come from the VICAR header; label dimensions "
                "come from `pvl_json`."
            ),
            mo.ui.table([asdict(row) for row in ingest_data.unexpected_shapes]),
        ]
    )
    return


@app.cell
def _(ingest_data, mo, plt):
    if ingest_data.daily_counts:
        _timeline_figure, _timeline_axis = plt.subplots(
            figsize=(12, 4), layout="constrained"
        )
        _timeline_axis.bar(
            [row.day for row in ingest_data.daily_counts],
            [row.image_count for row in ingest_data.daily_counts],
        )
        _timeline_axis.set(
            title="Images per day",
            xlabel="UTC day",
            ylabel="images",
        )
        _timeline_view = _timeline_figure
    else:
        _timeline_view = mo.md(
            "## Images per day\n\nNo timestamped images are available."
        )
    mo.vstack([_timeline_view])
    return


@app.cell
def _(ingest_data, thumbnail_figure):
    thumbnail_figure(
        ingest_data.random_thumbnails,
        "Deterministic random sample (up to 16 images)",
    )
    return


@app.cell
def _(ingest_data, thumbnail_figure):
    thumbnail_figure(
        ingest_data.closest_approach_thumbnails,
        "Images nearest Voyager 1 Saturn closest approach (up to 16)",
    )
    return


if __name__ == "__main__":
    app.run()
