"""Marimo diagnostics for curated OPUS geometry and metadata coverage."""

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
        "# OPUS geometry diagnostics\n\n"
        "Inspect one deterministic geometry record, the curated geometry "
        "distributions, and metadata join coverage."
    )
    mo.md(_intro)
    return


@app.cell
def _():
    from contextlib import closing

    import matplotlib.pyplot as plt

    from voyager_flyby.db import connect
    from voyager_flyby.diagnostics.opus import (
        example_geometry,
        geometry_distributions,
        join_coverage,
    )

    return (
        closing,
        connect,
        example_geometry,
        geometry_distributions,
        join_coverage,
        plt,
    )


@app.cell
def _(closing, connect, example_geometry, geometry_distributions, join_coverage):
    with closing(connect()) as connection:
        example_data = example_geometry(connection)
        distribution_data = geometry_distributions(connection)
        coverage_data = join_coverage(connection)
    return coverage_data, distribution_data, example_data


@app.cell
def _(example_data, mo):
    _items = [mo.md("## Example OPUS geometry row")]
    if example_data.message:
        _items.append(mo.callout(example_data.message, kind="warn"))
    if example_data.row is not None:
        _row = example_data.row
        _items.append(
            mo.ui.table(
                [
                    {
                        "product_id": _row.product_id,
                        "phase_angle_deg": _row.phase_angle_deg,
                        "sub_spacecraft_latitude_deg": (
                            _row.sub_spacecraft_latitude_deg
                        ),
                        "sub_spacecraft_longitude_deg": (
                            _row.sub_spacecraft_longitude_deg
                        ),
                        "ring_intercept_distance_km": (_row.ring_intercept_distance_km),
                        "opus_json": _row.opus_json,
                    }
                ],
                selection=None,
            )
        )
    mo.vstack(_items)
    return


@app.cell
def _(distribution_data, mo, plt):
    _items = [mo.md("## Geometry distributions")]
    if distribution_data.message:
        _items.append(mo.callout(distribution_data.message, kind="warn"))
    if distribution_data.series:
        _figure, _axes = plt.subplots(1, 3, figsize=(14, 4), squeeze=False)
        for _axis, _series in zip(_axes.ravel(), distribution_data.series, strict=True):
            if _series.values:
                _axis.hist(_series.values, bins="auto")
            else:
                _axis.text(0.5, 0.5, "no values", ha="center", va="center")
            _axis.set_title(_series.label)
            _axis.set_xlabel(_series.unit)
            _axis.set_ylabel("images")
        _figure.tight_layout()
        _items.append(_figure)
    elif not distribution_data.message:
        _items.append(mo.callout("No OPUS distributions are available.", kind="warn"))
    mo.vstack(_items)
    return


@app.cell
def _(coverage_data, mo, plt):
    _items = [mo.md("## Metadata join coverage")]
    if coverage_data.message:
        _items.append(mo.callout(coverage_data.message, kind="warn"))
    if coverage_data.total:
        _figure, _axis = plt.subplots(figsize=(6, 4))
        _axis.bar(
            ["with OPUS geometry", "without OPUS geometry"],
            [coverage_data.with_geometry, coverage_data.without_geometry],
        )
        _axis.set_ylabel("metadata images")
        _figure.tight_layout()
        _items.append(_figure)
    elif not coverage_data.message:
        _items.append(mo.callout("No metadata coverage is available.", kind="warn"))
    mo.vstack(_items)
    return


if __name__ == "__main__":
    app.run()
