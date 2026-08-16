import marimo

__generated_with = "0.23.15"
app = marimo.App(width="full")


@app.cell
def _():
    import marimo as mo
    import numpy as np
    import plotly.express as px
    import plotly.graph_objects as go

    from analysis.common import frame, missing_stage, open_readonly, table_exists

    connection = open_readonly()
    if connection is None or not table_exists(connection, "horizons_state"):
        dashboard = missing_stage(mo, "horizons")
    else:
        states = frame(
            connection,
            "SELECT * FROM horizons_state ORDER BY time",
        )
        states["distance_km"] = np.sqrt(
            states["x_km"] ** 2 + states["y_km"] ** 2 + states["z_km"] ** 2
        )
        states["speed_km_s"] = np.sqrt(
            states["vx_km_s"] ** 2 + states["vy_km_s"] ** 2 + states["vz_km_s"] ** 2
        )
        images = frame(
            connection,
            """
            SELECT product_id, image_time FROM image_metadata
            WHERE image_time IS NOT NULL ORDER BY image_time
            """,
        )
        start = states["time"].min()
        end = states["time"].max()
        images["coverage"] = np.where(
            (images["image_time"] >= start) & (images["image_time"] <= end),
            "inside",
            "outside",
        )
        coverage = go.Figure()
        for category, color in (("inside", "steelblue"), ("outside", "red")):
            subset = images[images["coverage"] == category]
            coverage.add_trace(
                go.Scatter(
                    x=subset["image_time"],
                    y=np.zeros(len(subset)),
                    mode="markers",
                    marker={"symbol": "line-ns", "size": 12, "color": color},
                    name=category,
                )
            )
        coverage.update_layout(title="Image timestamps over Horizons coverage")
        dashboard = mo.vstack(
            [
                mo.md("# Horizons diagnostics"),
                px.line_3d(
                    states,
                    x="x_km",
                    y="y_km",
                    z="z_km",
                    title="Voyager 1 trajectory around Saturn",
                ),
                mo.hstack(
                    [
                        px.line(
                            states,
                            x="time",
                            y="distance_km",
                            log_y=True,
                            title="Distance to Saturn",
                        ),
                        px.line(
                            states,
                            x="time",
                            y="speed_km_s",
                            title="Relative speed",
                        ),
                    ]
                ),
                coverage,
            ]
        )
        connection.close()
    mo.output.replace(dashboard)
    return


if __name__ == "__main__":
    app.run()
