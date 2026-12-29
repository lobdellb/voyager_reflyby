import marimo

__generated_with = "0.23.13"
app = marimo.App(width="medium")


@app.cell
def _():
    import marimo as mo
    import numpy as np
    import pandas as pd
    import plotly.express as px

    from voyager_flyby import db

    conn = db.connect()
    df_state = pd.read_sql_query(
        "SELECT time, x_km, y_km, z_km, vx_km_s, vy_km_s, vz_km_s"
        " FROM horizons_state ORDER BY time",
        conn,
        parse_dates=["time"],
    )
    df_state["distance_km"] = np.sqrt(df_state.x_km**2 + df_state.y_km**2 + df_state.z_km**2)
    df_state["speed_km_s"] = np.sqrt(
        df_state.vx_km_s**2 + df_state.vy_km_s**2 + df_state.vz_km_s**2
    )
    mo.md(f"# Horizons diagnostics — {len(df_state)} state vectors")
    return conn, df_state, mo, pd, px


@app.cell
def _(df_state, px):
    fig_3d = px.line_3d(
        df_state,
        x="x_km",
        y="y_km",
        z="z_km",
        title="Voyager 1 trajectory, Saturn-barycentric (km)",
    )
    fig_3d.update_layout(height=700)
    fig_3d
    return


@app.cell
def _(df_state, px):
    px.line(
        df_state, x="time", y="distance_km", log_y=True, title="Distance to Saturn barycenter (km)"
    )
    return


@app.cell
def _(df_state, px):
    px.line(df_state, x="time", y="speed_km_s", title="Relative speed magnitude (km/s)")
    return


@app.cell
def _(conn, df_state, mo, pd, px):
    df_images = pd.read_sql_query(
        "SELECT image_time FROM image_metadata WHERE image_time IS NOT NULL",
        conn,
        parse_dates=["image_time"],
    )
    lo, hi = df_state.time.min(), df_state.time.max()
    df_images["covered"] = (df_images.image_time >= lo) & (df_images.image_time <= hi)
    fig_rug = px.scatter(
        df_images,
        x="image_time",
        y=[0] * len(df_images),
        color="covered",
        color_discrete_map={True: "steelblue", False: "red"},
        title="Image timestamps vs Horizons coverage (red = outside fetched range)",
    )
    fig_rug.update_traces(marker={"symbol": "line-ns-open", "size": 12})
    fig_rug.update_yaxes(visible=False)
    n_out = int((~df_images.covered).sum())
    mo.vstack([mo.md(f"**{n_out} image(s) outside the fetched Horizons range.**"), fig_rug])
    return


if __name__ == "__main__":
    app.run()
