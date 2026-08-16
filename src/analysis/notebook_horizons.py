import marimo

__generated_with = "0.23.15"
app = marimo.App(width="full")


@app.cell
def _():
    import marimo as mo
    import numpy as np

    return mo, np


@app.cell
def _(mo, np):
    import matplotlib.pyplot as plt

    from analysis.notebook_common import rows

    states = rows("SELECT * FROM horizons_state ORDER BY time")
    if not states:
        dashboard = mo.md(
            "# Horizons diagnostics\n\nNo state vectors are available. "
            "Run `inv horizons` first."
        )
    else:
        times = [item["time"] for item in states]
        x_values = np.array([item["x_km"] for item in states])
        y_values = np.array([item["y_km"] for item in states])
        z_values = np.array([item["z_km"] for item in states])
        distances = np.sqrt(x_values**2 + y_values**2 + z_values**2)
        speeds = np.sqrt(
            np.array([item["vx_km_s"] for item in states]) ** 2
            + np.array([item["vy_km_s"] for item in states]) ** 2
            + np.array([item["vz_km_s"] for item in states]) ** 2
        )

        figure_trajectory = plt.figure(figsize=(8, 7))
        trajectory_axis = figure_trajectory.add_subplot(111, projection="3d")
        trajectory_axis.plot(x_values, y_values, z_values)
        trajectory_axis.scatter([0], [0], [0], c="orange", s=80, label="Saturn")
        trajectory_axis.set_xlabel("x (km)")
        trajectory_axis.set_ylabel("y (km)")
        trajectory_axis.set_zlabel("z (km)")
        trajectory_axis.legend()
        trajectory_axis.set_title("Voyager 1 Saturn-centered trajectory")

        figure_series, series_axes = plt.subplots(2, 1, figsize=(14, 7))
        series_axes[0].semilogy(times, distances)
        series_axes[0].set_ylabel("Distance (km)")
        series_axes[0].set_title("Distance to Saturn")
        series_axes[1].plot(times, speeds)
        series_axes[1].set_ylabel("Relative speed (km/s)")
        series_axes[1].set_title("Relative speed")
        figure_series.tight_layout()

        image_times = rows(
            """
            SELECT product_id, image_time
            FROM image_metadata
            WHERE image_time IS NOT NULL
            ORDER BY image_time
            """
        )
        lower, upper = times[0], times[-1]
        figure_coverage, coverage_axis = plt.subplots(figsize=(14, 2.5))
        for item in image_times:
            outside = not lower <= item["image_time"] <= upper
            coverage_axis.vlines(
                item["image_time"],
                0,
                1,
                color="red" if outside else "black",
                alpha=0.5,
            )
        coverage_axis.set_yticks([])
        coverage_axis.set_title(
            "Image timestamps over Horizons coverage (red = outside)"
        )
        figure_coverage.tight_layout()
        dashboard = mo.vstack(
            [
                mo.md("# Horizons diagnostics"),
                figure_trajectory,
                figure_series,
                figure_coverage,
            ]
        )
    dashboard
    return


if __name__ == "__main__":
    app.run()
