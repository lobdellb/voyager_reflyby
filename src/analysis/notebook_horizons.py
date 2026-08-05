"""Marimo diagnostic notebook for Horizons trajectory and time coverage."""

import marimo

__generated_with = "0.23.16"
app = marimo.App(width="full")


@app.cell
def _():
    import altair as alt
    import marimo as mo
    import pandas as pd
    import plotly.graph_objects as go

    from analysis.external_geometry_data import (
        load_horizons_diagnostics,
        open_readonly_database,
    )

    return alt, go, load_horizons_diagnostics, mo, open_readonly_database, pd


@app.cell
def _(mo):
    mo.md("""
    # Horizons trajectory diagnostics

    Inspect Voyager 1's Saturn-centered state vectors, distance, relative speed,
    and coverage of ingested image timestamps. Distances are Euclidean position
    magnitudes in kilometres and speeds are Euclidean velocity magnitudes in
    kilometres per second. This view uses only the loaded SQLite cache and does
    not contact JPL Horizons.
    """)
    return


@app.cell
def _(load_horizons_diagnostics, open_readonly_database):
    horizons_connection, horizons_open_error = open_readonly_database()
    if horizons_connection is None:
        horizons_data = None
    else:
        try:
            horizons_data = load_horizons_diagnostics(horizons_connection)
        finally:
            horizons_connection.close()
    return horizons_data, horizons_open_error


@app.cell
def _(horizons_data, horizons_open_error, mo):
    horizons_status = (
        horizons_open_error if horizons_data is None else horizons_data.message
    )
    mo.callout(
        horizons_status,
        kind=(
            "success"
            if horizons_data is not None
            and horizons_data.available
            and horizons_data.metadata_available
            else "warn"
        ),
    )
    return


@app.cell
def _(go, horizons_data, mo):
    if horizons_data is None or not horizons_data.state_rows:
        horizons_trajectory_view = mo.callout(
            "No Horizons vectors are available for a 3-D trajectory.", kind="warn"
        )
    else:
        horizons_x = [row["x_km"] for row in horizons_data.state_rows]
        horizons_y = [row["y_km"] for row in horizons_data.state_rows]
        horizons_z = [row["z_km"] for row in horizons_data.state_rows]
        horizons_hover = [row["time"].isoformat() for row in horizons_data.state_rows]
        horizons_time_colors = [
            row["time"].timestamp() for row in horizons_data.state_rows
        ]
        horizons_trajectory_figure = go.Figure()
        horizons_trajectory_figure.add_trace(
            go.Scatter3d(
                x=horizons_x,
                y=horizons_y,
                z=horizons_z,
                mode="lines+markers",
                marker={
                    "size": 2,
                    "color": horizons_time_colors,
                    "colorscale": "Viridis",
                },
                line={"width": 4, "color": "#4361ee"},
                text=horizons_hover,
                hovertemplate="%{text}<br>x=%{x:.0f} km<br>y=%{y:.0f} km"
                "<br>z=%{z:.0f} km<extra></extra>",
                name="Voyager 1",
            )
        )
        horizons_trajectory_figure.add_trace(
            go.Scatter3d(
                x=[0],
                y=[0],
                z=[0],
                mode="markers",
                marker={"size": 7, "color": "#e9c46a"},
                name="Saturn barycenter",
            )
        )
        horizons_trajectory_figure.update_layout(
            height=620,
            title="Voyager 1 trajectory in Saturn-centered coordinates",
            scene={
                "xaxis_title": "x (km)",
                "yaxis_title": "y (km)",
                "zaxis_title": "z (km)",
                "aspectmode": "data",
            },
        )
        horizons_trajectory_view = mo.ui.plotly(horizons_trajectory_figure)
    mo.vstack([mo.md("## Saturn-centered trajectory"), horizons_trajectory_view])
    return


@app.cell
def _(alt, horizons_data, mo, pd):
    if horizons_data is None or not horizons_data.state_rows:
        horizons_distance_view = mo.callout(
            "No Horizons vectors are available for the distance timeline.",
            kind="warn",
        )
    else:
        horizons_distance_frame = pd.DataFrame(horizons_data.state_rows)
        horizons_distance_view = (
            alt.Chart(horizons_distance_frame)
            .mark_line(point=True)
            .encode(
                x=alt.X("time:T", title="UTC time"),
                y=alt.Y(
                    "distance_km:Q",
                    title="Distance to Saturn barycenter (km, log scale)",
                    scale=alt.Scale(type="log"),
                ),
                tooltip=[
                    alt.Tooltip("time:T", title="UTC time"),
                    alt.Tooltip("distance_km:Q", title="Distance (km)", format=","),
                ],
            )
            .properties(height=320, title="Voyager 1 distance to Saturn")
        )
    mo.vstack([mo.md("## Distance timeline"), horizons_distance_view])
    return


@app.cell
def _(alt, horizons_data, mo, pd):
    if horizons_data is None or not horizons_data.state_rows:
        horizons_speed_view = mo.callout(
            "No Horizons vectors are available for the speed timeline.", kind="warn"
        )
    else:
        horizons_speed_frame = pd.DataFrame(horizons_data.state_rows)
        horizons_speed_view = (
            alt.Chart(horizons_speed_frame)
            .mark_line(point=True)
            .encode(
                x=alt.X("time:T", title="UTC time"),
                y=alt.Y("speed_km_s:Q", title="Relative speed (km/s)"),
                tooltip=[
                    alt.Tooltip("time:T", title="UTC time"),
                    alt.Tooltip("speed_km_s:Q", title="Speed (km/s)", format=".4f"),
                ],
            )
            .properties(height=320, title="Voyager 1 relative speed")
        )
    mo.vstack([mo.md("## Relative-speed timeline"), horizons_speed_view])
    return


@app.cell
def _(alt, horizons_data, mo, pd):
    if (
        horizons_data is None
        or horizons_data.coverage_start is None
        or horizons_data.coverage_end is None
    ):
        horizons_coverage_view = mo.callout(
            "No Horizons interval is available for timestamp coverage.", kind="warn"
        )
    elif not horizons_data.metadata_available:
        horizons_coverage_view = mo.callout(
            "image_metadata is missing, so timestamp coverage cannot be plotted.",
            kind="warn",
        )
    else:
        horizons_range_frame = pd.DataFrame(
            [
                {
                    "coverage_start": horizons_data.coverage_start,
                    "coverage_end": horizons_data.coverage_end,
                }
            ]
        )
        horizons_range_rule = (
            alt.Chart(horizons_range_frame)
            .mark_rule(strokeWidth=5, color="#4361ee")
            .encode(
                x=alt.X("coverage_start:T", title="UTC image time"),
                x2="coverage_end:T",
            )
        )
        horizons_image_frame = pd.DataFrame(horizons_data.image_time_rows)
        if horizons_image_frame.empty:
            horizons_coverage_view = mo.vstack(
                [
                    horizons_range_rule.properties(
                        height=120, title="Loaded Horizons interval"
                    ),
                    mo.callout(
                        "No non-NULL image timestamps are available for the rug plot."
                        f" NULL timestamps: {horizons_data.null_image_time_count:,}.",
                        kind="warn",
                    ),
                ]
            )
        else:
            horizons_rug = (
                alt.Chart(horizons_image_frame)
                .mark_tick(orient="vertical", thickness=2, size=32)
                .encode(
                    x=alt.X("image_time:T", title="UTC image time"),
                    color=alt.Color(
                        "coverage_status:N",
                        title="Timestamp coverage",
                        scale=alt.Scale(
                            domain=[
                                "Inside Horizons range",
                                "Outside Horizons range",
                            ],
                            range=["#2a9d8f", "#d62828"],
                        ),
                    ),
                    tooltip=[
                        "product_id:N",
                        alt.Tooltip("image_time:T", title="UTC image time"),
                        "coverage_status:N",
                    ],
                )
            )
            horizons_coverage_view = (
                (horizons_range_rule + horizons_rug)
                .properties(
                    height=160,
                    title=(
                        "Image timestamps over loaded Horizons range "
                        f"({horizons_data.null_image_time_count:,} NULL omitted)"
                    ),
                )
                .interactive()
            )
    mo.vstack(
        [
            mo.md(
                """
                ## Timestamp coverage overlay

                The blue rule is the inclusive Horizons interval. Each image
                timestamp is a rug mark; red marks fall outside the interval.
                Rows with `NULL` image time are counted in the title/status but
                cannot be positioned on the timeline.
                """
            ),
            horizons_coverage_view,
        ]
    )
    return


if __name__ == "__main__":
    app.run()
