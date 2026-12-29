import marimo

__generated_with = "0.24.0"
app = marimo.App(width="medium")


@app.cell
def _():
    import sys

    import marimo as mo
    import pandas as pd
    import plotly.express as px

    sys.path.insert(0, str(mo.notebook_dir()))
    import notebook_helpers as nh

    from voyager_flyby import db

    conn = db.connect()
    df_cog = pd.read_sql_query(
        """
        SELECT product_id, image_time, cog_row, cog_col, cog_spread_px, cog_edge_dist_px
        FROM image_cog JOIN image_metadata USING (product_id)
        WHERE cog_row IS NOT NULL
        ORDER BY image_time
        """,
        conn,
        parse_dates=["image_time"],
    )
    mo.md(
        f"# Center-of-gravity diagnostics — {len(df_cog)} rows\n\n"
        "**Limitations (build.md §4.5):** neither `cog_spread_px` nor `cog_edge_dist_px` is a "
        "standalone confidence signal. Near closest approach Saturn legitimately fills or "
        "leaves the frame, so small edge distances and large spreads are expected there, "
        "not red flags. A proper confidence needs Saturn's predicted size (later turn)."
    )
    return df_cog, mo, nh, px


@app.cell
def _(df_cog):
    df_cog[:4000].shape
    return


@app.cell
def _(df_cog, px):
    fig_xy = px.scatter(
        df_cog[:4000],
        x="cog_col",
        y="cog_row",
        color="image_time",
        opacity=0.6,
        title="CoG position (row/col), colored by time",
    )
    fig_xy.update_yaxes(autorange="reversed")  # row 0 at top, image convention
    fig_xy
    return


@app.cell
def _(df_cog, px):
    px.scatter(df_cog, x="image_time", y="cog_row", opacity=0.4, title="cog_row vs image_time")
    return


@app.cell
def _(df_cog, px):
    px.scatter(
        df_cog[:4000], x="image_time", y="cog_col", opacity=0.4, title="cog_col vs image_time"
    )
    return


@app.cell
def _(df_cog, px):
    px.scatter(
        df_cog[:4000],
        x="image_time",
        y="cog_spread_px",
        opacity=0.4,
        title="cog_spread_px vs image_time",
    )
    return


@app.cell
def _(df_cog, px):
    px.scatter(
        df_cog,
        x="image_time",
        y="cog_edge_dist_px",
        opacity=0.4,
        title="cog_edge_dist_px vs image_time",
    )
    return


@app.cell
def _(df_cog, mo, nh, px):
    df_marks = df_cog.iloc[:: max(len(df_cog) // 9, 1)].head(9)
    figs = []
    for row in df_marks.itertuples():
        fig = px.imshow(
            nh.rescale_for_display(nh.load_image(row.product_id)),
            color_continuous_scale="gray",
            zmin=0,
            zmax=255,
            title=f"{row.product_id}",
        )
        fig.add_scatter(
            x=[row.cog_col],
            y=[row.cog_row],
            mode="markers",
            marker={"color": "red", "size": 10, "symbol": "cross"},
            showlegend=False,
        )
        fig.update_layout(coloraxis_showscale=False, height=350, width=350)
        figs.append(fig)
    mo.vstack(
        [
            mo.md("## Frames across the timeline with CoG overlay (red cross)"),
            mo.hstack(figs[:3]),
            mo.hstack(figs[3:6]),
            mo.hstack(figs[6:9]),
        ]
    )
    return


if __name__ == "__main__":
    app.run()
