"""Marimo diagnostics for histogram normalization thresholds and examples."""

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
        "# Normalization diagnostics\n\n"
        "Inspect p99 and dynamic-range timelines alongside deterministic raw "
        "and rescaled image comparisons."
    )
    mo.md(_intro)
    return


@app.cell
def _():
    from contextlib import closing

    import matplotlib.pyplot as plt

    from voyager_flyby import config
    from voyager_flyby.db import connect
    from voyager_flyby.diagnostics.normalize import (
        normalization_timeline,
        sample_normalization_examples,
    )

    return (
        closing,
        config,
        connect,
        normalization_timeline,
        plt,
        sample_normalization_examples,
    )


@app.cell
def _(
    closing,
    config,
    connect,
    normalization_timeline,
    sample_normalization_examples,
):
    with closing(connect()) as _connection:
        timeline_data = normalization_timeline(_connection)
        example_data = sample_normalization_examples(
            _connection,
            images_dir=config.IMAGES_DIR,
            limit=6,
            seed=1980,
        )
    return example_data, timeline_data


@app.cell
def _(mo, plt, timeline_data):
    _items = [mo.md("## Brightness thresholds over time")]
    if timeline_data.message:
        _items.append(mo.callout(timeline_data.message, kind="warn"))
    if timeline_data.rows:
        _times = [row.image_time for row in timeline_data.rows]
        _p99 = [row.p99 for row in timeline_data.rows]
        _ranges = [row.dynamic_range for row in timeline_data.rows]
        _figure, (_p99_axis, _range_axis) = plt.subplots(
            2,
            1,
            figsize=(11, 7),
            sharex=True,
            layout="constrained",
        )
        _p99_axis.scatter(_times, _p99, s=8)
        _p99_axis.set_ylabel("p99")
        _p99_axis.set_title("p99 vs image time")
        _range_axis.scatter(_times, _ranges, s=8)
        _range_axis.set_ylabel("p99 - p01")
        _range_axis.set_xlabel("UTC image time")
        _range_axis.set_title("dynamic range vs image time")
        _items.append(_figure)
    elif not timeline_data.message:
        _items.append(
            mo.callout("No normalization timeline is available.", kind="warn")
        )
    mo.vstack(_items)
    return


@app.cell
def _(example_data, mo, plt):
    _items = [mo.md("## Raw and rescaled examples")]
    if example_data.message:
        _items.append(mo.callout(example_data.message, kind="warn"))
    if example_data.rows:
        _figure, _axes = plt.subplots(
            len(example_data.rows),
            2,
            figsize=(8, 4 * len(example_data.rows)),
            squeeze=False,
            layout="constrained",
        )
        for _axes_row, _example in zip(_axes, example_data.rows, strict=True):
            _raw_axis, _scaled_axis = _axes_row
            _caption = (
                f"{_example.product_id}\np01={_example.p01:g}, p99={_example.p99:g}"
            )
            if _example.raw_image is None:
                _raw_axis.text(
                    0.5,
                    0.5,
                    _example.load_error or "image unavailable",
                    ha="center",
                    va="center",
                    wrap=True,
                )
                _scaled_axis.text(
                    0.5,
                    0.5,
                    "rescale unavailable",
                    ha="center",
                    va="center",
                )
            else:
                _raw_axis.imshow(_example.raw_image, cmap="gray")
                _scaled_axis.imshow(
                    _example.rescaled_image,
                    cmap="gray",
                    vmin=0.0,
                    vmax=1.0,
                )
            _raw_axis.set_title(f"{_caption}\nraw")
            _scaled_axis.set_title(f"{_caption}\nrescaled")
            _raw_axis.axis("off")
            _scaled_axis.axis("off")
        _items.append(_figure)
    elif not example_data.message:
        _items.append(
            mo.callout("No normalization examples are available.", kind="warn")
        )
    mo.vstack(_items)
    return


if __name__ == "__main__":
    app.run()
