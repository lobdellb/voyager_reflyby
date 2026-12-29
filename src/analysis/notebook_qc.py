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
    mo.md("# QC diagnostics")
    return conn, mo, nh, pd, px


@app.cell
def _(conn, mo, pd):
    df_reasons = pd.read_sql_query(
        """
        SELECT
          SUM(is_used = 1) AS used,
          SUM(is_hand_flagged_bad = 1) AS hand_flagged_bad,
          SUM(is_saturn_target = 0) AS not_saturn_target,
          SUM(is_used IS NULL) AS qc_not_run,
          COUNT(*) AS total
        FROM image_metadata
        """,
        conn,
    )
    mo.vstack([mo.md("## Counts by exclusion reason (not mutually exclusive)"), df_reasons])
    return


@app.cell
def _(conn, pd, px):
    df_daily_used = pd.read_sql_query(
        "SELECT DATE(image_time) AS day, CASE is_used WHEN 1 THEN 'used' ELSE 'excluded' END"
        " AS status, COUNT(*) AS n FROM image_metadata WHERE image_time IS NOT NULL"
        " GROUP BY 1, 2 ORDER BY 1",
        conn,
    )
    px.bar(
        df_daily_used,
        x="day",
        y="n",
        color="status",
        title="Used vs excluded images per day",
    )
    return


@app.cell
def _(conn, mo, nh, pd):
    df_excluded = pd.read_sql_query(
        """
        SELECT product_id,
               CASE WHEN is_hand_flagged_bad = 1 THEN 'hand-flagged'
                    ELSE 'target: ' || COALESCE(target_name, '?') END AS reason
        FROM image_metadata JOIN pipeline_state USING (product_id)
        WHERE stage = 'ingest' AND is_used = 0
        ORDER BY RANDOM() LIMIT 16
        """,
        conn,
    )
    mo.vstack(
        [
            mo.md("## 16 random excluded images, with reason"),
            nh.thumbnail_grid(
                df_excluded["product_id"].tolist(),
                captions=[
                    f"{p} ({r})"
                    for p, r in zip(df_excluded["product_id"], df_excluded["reason"], strict=True)
                ],
            ),
        ]
    )
    return


if __name__ == "__main__":
    app.run()
