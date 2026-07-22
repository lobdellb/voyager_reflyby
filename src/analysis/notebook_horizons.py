import marimo

__generated_with = "0.1.0"
app = marimo.App(width="medium")


@app.cell
def __():
    import sqlite3

    import marimo as mo
    import matplotlib.pyplot as plt
    import numpy as np
    import pandas as pd

    import voyager_flyby.config as config

    return config, marimo, mo, np, pd, plt, sqlite3


@app.cell
def __(config, mo, sqlite3):
    mo.md("# Horizons State Diagnostics")
    conn = sqlite3.connect(config.DB_PATH)
    return (conn,)


@app.cell
def __(conn, mo, pd):
    df_horizons = pd.read_sql_query("SELECT * FROM horizons_state", conn)
    mo.md(f"Loaded **{len(df_horizons)}** records from `horizons_state`.")
    return (df_horizons,)


@app.cell
def __(df_horizons, mo, plt):
    # Trajectory 3D Plot
    if not df_horizons.empty:
        fig = plt.figure(figsize=(7, 6))
        ax = fig.add_subplot(projection="3d")

        # Plot V1 trajectory relative to Saturn barycenter (0, 0, 0)
        x = df_horizons["x_km"] / 1e6  # million km
        y = df_horizons["y_km"] / 1e6
        z = df_horizons["z_km"] / 1e6

        ax.plot(x, y, z, color="#ff7043", label="Voyager 1")
        ax.scatter([0], [0], [0], color="#fbc02d", s=150, label="Saturn")

        ax.set_title("Voyager 1 Trajectory relative to Saturn Barycenter")
        ax.set_xlabel("X (Million km)")
        ax.set_ylabel("Y (Million km)")
        ax.set_zlabel("Z (Million km)")
        ax.legend()
        plt.tight_layout()
        trajectory_plot = mo.as_html(fig)
        plt.close()
    else:
        trajectory_plot = "No Horizons data found."

    trajectory_plot
    return ax, fig, trajectory_plot, x, y, z


@app.cell
def __(df_horizons, mo, np, pd, plt):
    # Compute distance and speed
    if not df_horizons.empty:
        df_horizons["time_dt"] = pd.to_datetime(df_horizons["time"])
        df_horizons["distance_km"] = np.sqrt(
            df_horizons["x_km"] ** 2 + df_horizons["y_km"] ** 2 + df_horizons["z_km"] ** 2
        )
        df_horizons["speed_km_s"] = np.sqrt(
            df_horizons["vx_km_s"] ** 2 + df_horizons["vy_km_s"] ** 2 + df_horizons["vz_km_s"] ** 2
        )

        # Plot distance
        fig, ax = plt.subplots(figsize=(8, 3.5))
        ax.plot(df_horizons["time_dt"], df_horizons["distance_km"], color="#0288d1")
        ax.set_yscale("log")
        ax.set_title("Voyager 1 Distance to Saturn Barycenter (log y)")
        ax.set_ylabel("Distance (km)")
        ax.set_xlabel("Time")
        plt.tight_layout()
        dist_plot = mo.as_html(fig)
        plt.close()

        # Plot speed
        fig, ax = plt.subplots(figsize=(8, 3.5))
        ax.plot(df_horizons["time_dt"], df_horizons["speed_km_s"], color="#388e3c")
        ax.set_title("Voyager 1 Speed relative to Saturn Barycenter")
        ax.set_ylabel("Speed (km/s)")
        ax.set_xlabel("Time")
        plt.tight_layout()
        speed_plot = mo.as_html(fig)
        plt.close()
    else:
        dist_plot = "No data."
        speed_plot = "No data."

    return dist_plot, speed_plot


@app.cell
def __(dist_plot, mo, speed_plot):
    mo.vstack([dist_plot, speed_plot])
    return


@app.cell
def __(conn, df_horizons, mo, pd, plt):
    # Coverage check and rug plot of image times
    df_img = pd.read_sql_query("SELECT product_id, image_time FROM image_metadata", conn)

    if not df_horizons.empty and not df_img.empty:
        df_img["time_dt"] = pd.to_datetime(df_img["image_time"])
        df_horizons["time_dt"] = pd.to_datetime(df_horizons["time"])

        h_min = df_horizons["time_dt"].min()
        h_max = df_horizons["time_dt"].max()

        # Identify inside vs outside bounds
        df_img["in_bounds"] = (df_img["time_dt"] >= h_min) & (df_img["time_dt"] <= h_max)
        inside_times = df_img[df_img["in_bounds"]]["time_dt"]
        outside_times = df_img[~df_img["in_bounds"]]["time_dt"]

        fig, ax = plt.subplots(figsize=(10, 2))
        ax.axhspan(0, 1, facecolor="#e0e0e0", alpha=0.5, label="Horizons Coverage Range")
        ax.set_xlim(h_min - pd.Timedelta(days=2), h_max + pd.Timedelta(days=2))

        # Draw rug plot
        ax.vlines(inside_times, 0, 0.8, colors="#1b5e20", alpha=0.5, label="Image Time (Covered)")
        if not outside_times.empty:
            ax.vlines(
                outside_times,
                0.2,
                1.0,
                colors="#b71c1c",
                alpha=0.9,
                label="Image Time (Out of Bounds!)",
            )

        ax.set_title("Image Timestamp Rug Plot Over Horizons State Span")
        ax.get_yaxis().set_visible(False)
        ax.legend(loc="upper right")
        plt.tight_layout()
        rug_plot = mo.as_html(fig)
        plt.close()
    else:
        rug_plot = "No image timestamps or Horizons vectors found."

    rug_plot
    return df_img, h_max, h_min, inside_times, outside_times, rug_plot


if __name__ == "__main__":
    app.run()
