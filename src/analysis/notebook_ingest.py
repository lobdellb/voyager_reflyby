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
    mo.md("# Ingest diagnostics")
    return conn, mo, nh, pd, px


@app.cell
def _(conn, pd, px):
    df_target = pd.read_sql_query(
        "SELECT target_name, COUNT(*) AS n FROM image_metadata GROUP BY 1 ORDER BY n DESC",
        conn,
    )
    px.bar(df_target, x="target_name", y="n", title="Image count by target_name")
    return


@app.cell
def _(conn, pd, px):
    df_filter = pd.read_sql_query(
        "SELECT filter_name, COUNT(*) AS n FROM image_metadata GROUP BY 1 ORDER BY n DESC",
        conn,
    )
    px.bar(df_filter, x="filter_name", y="n", title="Image count by filter_name")
    return


@app.cell
def _(conn, pd, px):
    df_instrument = pd.read_sql_query(
        "SELECT instrument_name, COUNT(*) AS n FROM image_metadata GROUP BY 1", conn
    )
    px.bar(
        df_instrument,
        x="instrument_name",
        y="n",
        title="Image count by instrument_name (sanity: NA/WA only)",
    )
    return


@app.cell
def _(conn, pd, px):
    df_daily = pd.read_sql_query(
        "SELECT DATE(image_time) AS day, COUNT(*) AS n FROM image_metadata"
        " WHERE image_time IS NOT NULL GROUP BY 1 ORDER BY 1",
        conn,
    )
    px.bar(df_daily, x="day", y="n", title="Images per day (approach → flyby → depart)")
    return


@app.cell
def _(conn, mo, nh, pd):
    df_random = pd.read_sql_query(
        "SELECT product_id FROM image_metadata"
        " JOIN pipeline_state USING (product_id) WHERE stage = 'ingest'"
        " ORDER BY RANDOM() LIMIT 16",
        conn,
    )
    mo.vstack(
        [
            mo.md("## 16 random ingested images"),
            nh.thumbnail_grid(df_random["product_id"].tolist()),
        ]
    )
    return


@app.cell
def _(conn, mo, nh, pd):
    df_close = pd.read_sql_query(
        "SELECT product_id FROM image_metadata"
        " JOIN pipeline_state USING (product_id) WHERE stage = 'ingest'"
        " AND image_time IS NOT NULL"
        " ORDER BY ABS(JULIANDAY(image_time) - JULIANDAY(?)) LIMIT 16",
        conn,
        params=[nh.CLOSEST_APPROACH.isoformat()],
    )
    mo.vstack(
        [
            mo.md(f"## 16 images nearest closest approach ({nh.CLOSEST_APPROACH:%Y-%m-%d %H:%M})"),
            nh.thumbnail_grid(df_close["product_id"].tolist()),
        ]
    )
    return


if __name__ == "__main__":
    app.run()
