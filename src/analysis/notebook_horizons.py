"""Marimo diagnostics for Saturn-centered Horizons state vectors."""

import marimo

__generated_with = "0.23.16"
app = marimo.App(width="medium")


@app.cell
def _():
    from contextlib import closing

    import marimo as mo
    import matplotlib.pyplot as plt

    from voyager_flyby.db import connect
    from voyager_flyby.diagnostics.horizons import load_horizons_diagnostics

    return closing, connect, load_horizons_diagnostics, mo, plt


@app.cell
def _(mo):
    mo.md(r"""
    # Horizons diagnostics

    Voyager 1 state relative to the Saturn barycenter, with image-time
    coverage of the loaded interval.
    """)
    return


@app.cell
def _(closing, connect, load_horizons_diagnostics):
    with closing(connect()) as connection:
        horizons_data = load_horizons_diagnostics(connection)
    return (horizons_data,)


@app.cell
def _(horizons_data, mo):
    _notices = [
        message
        for message in (
            horizons_data.trajectory.message,
            horizons_data.coverage.message,
        )
        if message
    ]
    if _notices:
        _status = mo.callout(" ".join(_notices), kind="warn")
    else:
        _status = mo.md(
            "Horizons trajectory and image-time coverage loaded successfully."
        )
    mo.vstack([_status])
    return


@app.cell
def _(horizons_data, mo, plt):
    _points = horizons_data.trajectory.points
    _items = [mo.md("## Saturn-centered 3-D trajectory")]
    if _points:
        _figure = plt.figure(figsize=(8, 7), layout="constrained")
        _axis = _figure.add_subplot(111, projection="3d")
        _axis.plot(
            [point.x_km for point in _points],
            [point.y_km for point in _points],
            [point.z_km for point in _points],
        )
        _axis.scatter([0], [0], [0], color="gold", label="Saturn barycenter")
        _axis.set(
            xlabel="x (km)",
            ylabel="y (km)",
            zlabel="z (km)",
        )
        _axis.legend()
        _items.append(_figure)
    else:
        _items.append(mo.callout("No trajectory samples are available.", kind="warn"))
    mo.vstack(_items)
    return


@app.cell
def _(horizons_data, mo, plt):
    _positive_points = [
        point for point in horizons_data.trajectory.points if point.distance_km > 0
    ]
    _items = [mo.md("## Distance to Saturn")]
    if _positive_points:
        _figure, _axis = plt.subplots(figsize=(10, 4), layout="constrained")
        _axis.plot(
            [point.time for point in _positive_points],
            [point.distance_km for point in _positive_points],
        )
        _axis.set_yscale("log")
        _axis.set(xlabel="UTC time", ylabel="distance (km)")
        _figure.autofmt_xdate()
        _items.append(_figure)
    else:
        _items.append(
            mo.callout("No positive distance samples are available.", kind="warn")
        )
    mo.vstack(_items)
    return


@app.cell
def _(horizons_data, mo, plt):
    _points = horizons_data.trajectory.points
    _items = [mo.md("## Relative speed magnitude")]
    if _points:
        _figure, _axis = plt.subplots(figsize=(10, 4), layout="constrained")
        _axis.plot(
            [point.time for point in _points],
            [point.speed_km_s for point in _points],
        )
        _axis.set(xlabel="UTC time", ylabel="relative speed (km/s)")
        _figure.autofmt_xdate()
        _items.append(_figure)
    else:
        _items.append(mo.callout("No speed samples are available.", kind="warn"))
    mo.vstack(_items)
    return


@app.cell
def _(horizons_data, mo, plt):
    _coverage = horizons_data.coverage
    _items = [mo.md("## Image-time coverage")]
    if _coverage.coverage_start is not None and _coverage.coverage_end is not None:
        _figure, _axis = plt.subplots(figsize=(10, 2.5), layout="constrained")
        _axis.axvspan(
            _coverage.coverage_start,
            _coverage.coverage_end,
            color="tab:blue",
            alpha=0.12,
            label="Horizons range",
        )
        if _coverage.markers:
            _axis.scatter(
                [marker.image_time for marker in _coverage.markers],
                [0 for _marker in _coverage.markers],
                c=[
                    "tab:blue" if marker.in_range else "red"
                    for marker in _coverage.markers
                ],
                marker="|",
                s=180,
                label="image times (red = outside)",
            )
        _axis.set_yticks([])
        _axis.set_xlabel("UTC time")
        _axis.legend(loc="upper center")
        _figure.autofmt_xdate()
        _items.append(_figure)
    else:
        _items.append(
            mo.callout("No Horizons interval is available for coverage.", kind="warn")
        )
    mo.vstack(_items)
    return


if __name__ == "__main__":
    app.run()
