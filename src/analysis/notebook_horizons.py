import marimo

__generated_with = "0.13.15"
app = marimo.App(width="full")


@app.cell
def _():
    import marimo as mo
    import matplotlib.pyplot as plt
    import numpy as np

    from voyager_flyby import db

    return db, mo, np, plt


@app.cell
def _(db):
    connection = db.connect()
    rows = connection.execute("SELECT * FROM horizons_state ORDER BY time").fetchall()
    image_times = [
        row["image_time"]
        for row in connection.execute("SELECT image_time FROM image_metadata")
    ]
    return connection, image_times, rows


@app.cell
def _(mo):
    mo.md(
        r"""
# Horizons state
"""
    )
    return


@app.cell
def _(np, plt, rows):
    _figure = plt.figure(figsize=(14, 10))
    _trajectory = _figure.add_subplot(2, 2, 1, projection="3d")
    _trajectory.plot(
        [row["x_km"] for row in rows],
        [row["y_km"] for row in rows],
        [row["z_km"] for row in rows],
    )
    _trajectory.set_title("Saturn-centered trajectory")
    _distance = _figure.add_subplot(2, 2, 2)
    _distance.semilogy(
        [row["time"] for row in rows],
        [np.linalg.norm([row["x_km"], row["y_km"], row["z_km"]]) for row in rows],
    )
    _distance.set_title("Distance")
    _speed = _figure.add_subplot(2, 2, 3)
    _speed.plot(
        [row["time"] for row in rows],
        [
            np.linalg.norm([row["vx_km_s"], row["vy_km_s"], row["vz_km_s"]])
            for row in rows
        ],
    )
    _speed.set_title("Relative speed")
    _figure.tight_layout()
    _figure  # noqa: B018
    return


@app.cell
def _(image_times, plt, rows):
    _figure, _axis = plt.subplots(figsize=(14, 2))
    if rows:
        _first, _last = rows[0]["time"], rows[-1]["time"]
        _colors = [
            "black" if _first <= _time <= _last else "red" for _time in image_times
        ]
        _axis.scatter(image_times, [0] * len(image_times), c=_colors, marker="|")
        _axis.axvspan(_first, _last, alpha=0.15)
    _axis.set_yticks([])
    _axis.set_title("Image timestamp coverage")
    _figure.tight_layout()
    _figure  # noqa: B018
    return


if __name__ == "__main__":
    app.run()
