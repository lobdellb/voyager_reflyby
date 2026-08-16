import marimo

__generated_with = "0.23.15"
app = marimo.App(width="full")


@app.cell
def _():
    import sqlite3

    import marimo as mo
    import matplotlib.pyplot as plt
    import numpy as np

    from voyager_flyby import config

    return config, mo, np, plt, sqlite3


@app.cell
def _(config, sqlite3):
    database = sqlite3.connect(config.DB_PATH)
    database.row_factory = sqlite3.Row
    try:
        states = [
            dict(row)
            for row in database.execute("SELECT * FROM horizons_state ORDER BY time")
        ]
        image_times = [
            row["image_time"]
            for row in database.execute(
                "SELECT image_time FROM image_metadata WHERE image_time IS NOT NULL"
            )
        ]
    except sqlite3.OperationalError:
        states, image_times = [], []
    database.close()
    return image_times, states


@app.cell
def _(image_times, mo, np, plt, states):
    if not states:
        view = mo.md(
            "# Horizons diagnostics\n\nNo state vectors exist. Run `inv horizons`."
        )
    else:
        x = np.array([row["x_km"] for row in states])
        y = np.array([row["y_km"] for row in states])
        z = np.array([row["z_km"] for row in states])
        times = [row["time"] for row in states]
        distance = np.sqrt(x * x + y * y + z * z)
        speed = np.sqrt(
            np.array([row["vx_km_s"] for row in states]) ** 2
            + np.array([row["vy_km_s"] for row in states]) ** 2
            + np.array([row["vz_km_s"] for row in states]) ** 2
        )

        trajectory = plt.figure(figsize=(7, 6))
        axis3d = trajectory.add_subplot(111, projection="3d")
        axis3d.plot(x, y, z)
        axis3d.scatter([0], [0], [0], color="gold", label="Saturn")
        axis3d.set_title("Voyager 1 in Saturn-centered coordinates")
        axis3d.legend()

        timelines, axes = plt.subplots(3, 1, figsize=(11, 8))
        axes[0].plot(times, distance)
        axes[0].set_yscale("log")
        axes[0].set_title("Distance to Saturn")
        axes[1].plot(times, speed)
        axes[1].set_title("Relative speed")
        start, stop = times[0], times[-1]
        in_range = [value for value in image_times if start <= value <= stop]
        outside = [value for value in image_times if value < start or value > stop]
        axes[2].eventplot(in_range, colors="black", lineoffsets=1)
        axes[2].eventplot(outside, colors="red", lineoffsets=0)
        axes[2].set_title("Image-time coverage (outside in red)")
        timelines.tight_layout()
        view = mo.vstack([mo.md("# Horizons diagnostics"), trajectory, timelines])
    view
    return


if __name__ == "__main__":
    app.run()
