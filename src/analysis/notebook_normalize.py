import marimo

__generated_with = "0.23.13"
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
    df_norm = pd.read_sql_query(
        """
        SELECT product_id, image_time, p01, p99, p99 - p01 AS spread
        FROM histogram_norm JOIN image_metadata USING (product_id)
        ORDER BY image_time
        """,
        conn,
        parse_dates=["image_time"],
    )
    mo.md(f"# Normalizer diagnostics — {len(df_norm)} rows")
    return df_norm, mo, nh, px


@app.cell
def _(df_norm, px):
    px.scatter(df_norm, x="image_time", y="p99", opacity=0.4, title="p99 vs image_time")
    return


@app.cell
def _(df_norm, px):
    px.scatter(df_norm, x="image_time", y="spread", opacity=0.4, title="p99 − p01 vs image_time")
    return


@app.cell
def _(df_norm, mo, nh):
    df_sample = df_norm.iloc[:: max(len(df_norm) // 4, 1)].head(4)
    pids = df_sample["product_id"].tolist()
    raw_captions = [f"{p} raw" for p in pids]
    norm_captions = [
        f"{p} ({row.p01:.0f}..{row.p99:.0f})"
        for p, row in zip(pids, df_sample.itertuples(), strict=True)
    ]
    thresholds = {
        p: (row.p01, row.p99) for p, row in zip(pids, df_sample.itertuples(), strict=True)
    }
    mo.vstack(
        [
            mo.md("## Raw (self-scaled) vs rescaled-by-stored-thresholds"),
            nh.thumbnail_grid(pids, captions=raw_captions, n_cols=4),
            nh.thumbnail_grid(pids, captions=norm_captions, n_cols=4, thresholds=thresholds),
        ]
    )
    return


if __name__ == "__main__":
    app.run()
