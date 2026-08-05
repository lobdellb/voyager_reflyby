"""Marimo diagnostic notebook for raw center-of-gravity measurements."""

import marimo

__generated_with = "0.23.16"
app = marimo.App(width="full")


@app.cell
def _():
    from pathlib import Path

    import altair as alt
    import marimo as mo
    import pandas as pd

    from analysis.image_metrics_data import (
        load_cog_diagnostics,
        load_cog_overlay,
        open_readonly_database,
    )
    from voyager_flyby import config

    return (
        Path,
        alt,
        config,
        load_cog_diagnostics,
        load_cog_overlay,
        mo,
        open_readonly_database,
        pd,
    )


@app.cell
def _(mo):
    mo.md("""
    # Center-of-gravity diagnostics

    Inspect the raw intensity-weighted centroid, RMS spread, and nearest-edge
    distance. These quantities change naturally with Saturn's apparent size and
    position, so this notebook shows them separately rather than collapsing them
    into a single score. Image overlays are rendered from source pickles on
    demand and are never cached here.
    """)
    return


@app.cell
def _(load_cog_diagnostics, open_readonly_database):
    cog_connection, cog_open_error = open_readonly_database()
    if cog_connection is None:
        cog_data = None
    else:
        try:
            cog_data = load_cog_diagnostics(cog_connection)
        finally:
            cog_connection.close()
    return cog_data, cog_open_error


@app.cell
def _(cog_data, cog_open_error, mo):
    cog_status = cog_open_error if cog_data is None else cog_data.message
    mo.callout(
        cog_status,
        kind="success" if cog_data is not None and cog_data.available else "warn",
    )
    return


@app.cell
def _(alt, cog_data, mo, pd):
    if cog_data is None or not cog_data.timeline_rows:
        cog_position_view = mo.callout(
            "No complete timestamped CoG rows are available for the position plot.",
            kind="warn",
        )
    else:
        cog_position_frame = pd.DataFrame(cog_data.timeline_rows)
        cog_position_view = (
            alt.Chart(cog_position_frame)
            .mark_circle(size=45, opacity=0.75)
            .encode(
                x=alt.X("cog_col:Q", title="CoG column (px)"),
                y=alt.Y(
                    "cog_row:Q",
                    title="CoG row (px; 0 at top)",
                    scale=alt.Scale(reverse=True),
                ),
                color=alt.Color(
                    "image_time:T",
                    title="UTC image time",
                    scale=alt.Scale(scheme="viridis"),
                ),
                tooltip=[
                    "product_id:N",
                    alt.Tooltip("image_time:T", title="UTC image time"),
                    alt.Tooltip("cog_row:Q", format=".2f"),
                    alt.Tooltip("cog_col:Q", format=".2f"),
                ],
            )
            .properties(height=520, title="CoG position colored by image time")
            .interactive()
        )
    mo.vstack([mo.md("## Position in the 1000×1000 frame"), cog_position_view])
    return


@app.cell
def _(alt, cog_data, mo, pd):
    if cog_data is None or not cog_data.timeline_rows:
        cog_coordinate_timeline_view = mo.callout(
            "No complete timestamped CoG rows are available for coordinate timelines.",
            kind="warn",
        )
    else:
        cog_coordinate_frame = pd.DataFrame(cog_data.timeline_rows).melt(
            id_vars=["product_id", "image_time"],
            value_vars=["cog_row", "cog_col"],
            var_name="coordinate",
            value_name="coordinate_px",
        )
        cog_coordinate_timeline_view = (
            alt.Chart(cog_coordinate_frame)
            .mark_line(point=alt.OverlayMarkDef(size=22), opacity=0.75)
            .encode(
                x=alt.X("image_time:T", title="UTC image time"),
                y=alt.Y("coordinate_px:Q", title="Coordinate (px)"),
                color=alt.Color(
                    "coordinate:N",
                    title="Coordinate",
                    scale=alt.Scale(
                        domain=["cog_row", "cog_col"],
                        range=["#4361ee", "#e76f51"],
                    ),
                ),
                tooltip=[
                    "product_id:N",
                    alt.Tooltip("image_time:T", title="UTC image time"),
                    "coordinate:N",
                    alt.Tooltip("coordinate_px:Q", format=".2f"),
                ],
            )
            .properties(height=330, title="CoG row and column over time")
            .interactive()
        )
    mo.vstack([mo.md("## Coordinate timelines"), cog_coordinate_timeline_view])
    return


@app.cell
def _(alt, cog_data, mo, pd):
    if cog_data is None or not cog_data.timeline_rows:
        cog_shape_timeline_view = mo.callout(
            "No complete timestamped CoG rows are available for spread/edge timelines.",
            kind="warn",
        )
    else:
        cog_shape_frame = pd.DataFrame(cog_data.timeline_rows).melt(
            id_vars=["product_id", "image_time"],
            value_vars=["cog_spread_px", "cog_edge_dist_px"],
            var_name="diagnostic",
            value_name="distance_px",
        )
        cog_shape_timeline_view = (
            alt.Chart(cog_shape_frame)
            .mark_line(point=alt.OverlayMarkDef(size=22), opacity=0.75)
            .encode(
                x=alt.X("image_time:T", title="UTC image time"),
                y=alt.Y("distance_px:Q", title="Distance (px)"),
                color=alt.Color(
                    "diagnostic:N",
                    title="Raw diagnostic",
                    scale=alt.Scale(
                        domain=["cog_spread_px", "cog_edge_dist_px"],
                        range=["#6a4c93", "#2a9d8f"],
                    ),
                ),
                tooltip=[
                    "product_id:N",
                    alt.Tooltip("image_time:T", title="UTC image time"),
                    "diagnostic:N",
                    alt.Tooltip("distance_px:Q", format=".2f"),
                ],
            )
            .properties(height=330, title="RMS spread and nearest-edge distance")
            .interactive()
        )
    mo.vstack(
        [
            mo.md(
                """
                ## Spread and edge-distance timelines

                Large spread can be expected near closest approach, and small
                edge distance can be expected when Saturn is genuinely
                off-frame. Interpret both as raw measurements.
                """
            ),
            cog_shape_timeline_view,
        ]
    )
    return


@app.cell
def _(Path, cog_data, config, load_cog_overlay, mo):
    if cog_data is None or not cog_data.samples:
        cog_overlay_view = mo.callout(
            "No complete timestamped CoG rows are available for overlays.",
            kind="warn",
        )
    else:
        cog_overlay_cards = []
        for cog_sample in cog_data.samples:
            cog_overlay_image, cog_overlay_error = load_cog_overlay(
                cog_sample, images_dir=Path(config.IMAGES_DIR)
            )
            cog_overlay_caption = (
                f"{cog_sample.product_id} — {cog_sample.image_time.isoformat()} — "
                f"row={cog_sample.cog_row:.1f}, col={cog_sample.cog_col:.1f}"
            )
            if cog_overlay_error is not None:
                cog_overlay_cards.append(
                    mo.callout(
                        f"{cog_overlay_caption}\n\n{cog_overlay_error}", kind="warn"
                    )
                )
            else:
                cog_overlay_cards.append(
                    mo.image(
                        cog_overlay_image,
                        width=250,
                        caption=cog_overlay_caption,
                    )
                )
        cog_overlay_view = mo.hstack(
            cog_overlay_cards, justify="start", align="start", wrap=True, gap=1
        )
    mo.vstack(
        [
            mo.md(
                """
                ## Time-sampled CoG overlays

                Samples are evenly spaced through timestamp order and include
                both timeline endpoints. The red dot uses x=column, y=row.
                """
            ),
            cog_overlay_view,
        ]
    )
    return


if __name__ == "__main__":
    app.run()
