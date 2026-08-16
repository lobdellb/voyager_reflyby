import marimo

__generated_with = "0.23.15"
app = marimo.App(width="full")


@app.cell
def _():
    import marimo as mo
    import plotly.express as px

    from analysis.common import (
        frame,
        missing_stage,
        open_readonly,
        table_exists,
        thumbnail_grid,
    )

    connection = open_readonly()
    ready = (
        connection is not None
        and table_exists(connection, "image_metadata")
        and connection.execute(
            "SELECT COUNT(*) FROM image_metadata WHERE is_used IS NOT NULL"
        ).fetchone()[0]
    )
    if not ready:
        dashboard = missing_stage(mo, "qc")
    else:
        reasons = (
            frame(
                connection,
                """
            SELECT
              SUM(is_hand_flagged_bad = 1) AS hand_flagged,
              SUM(is_saturn_target = 0) AS off_target,
              SUM(has_image_time = 0) AS missing_time,
              SUM(is_expected_shape = 0) AS wrong_shape,
              SUM(
                is_hand_flagged_bad + (1-is_saturn_target) +
                (1-has_image_time) + (1-is_expected_shape) > 1
              ) AS multiple_reasons
            FROM image_metadata
            """,
            )
            .T.reset_index(names="reason")
            .rename(columns={0: "count"})
        )
        timeline = frame(
            connection,
            """
            SELECT DATE(image_time) AS day,
                   CASE is_used WHEN 1 THEN 'used' ELSE 'excluded' END AS decision,
                   COUNT(*) AS count
            FROM image_metadata
            WHERE image_time IS NOT NULL
            GROUP BY day, decision
            ORDER BY day, decision
            """,
        )
        excluded = frame(
            connection,
            """
            SELECT product_id,
                   TRIM(
                     CASE WHEN is_hand_flagged_bad THEN 'hand-flagged ' ELSE '' END ||
                     CASE WHEN NOT is_saturn_target THEN 'off-target ' ELSE '' END ||
                     CASE WHEN NOT has_image_time THEN 'untimed ' ELSE '' END ||
                     CASE WHEN NOT is_expected_shape THEN 'wrong-shape' ELSE '' END
                   ) AS reason
            FROM image_metadata
            WHERE is_used = 0
            ORDER BY product_id
            LIMIT 24
            """,
        )
        excluded["caption"] = excluded["product_id"] + " — " + excluded["reason"]
        dashboard = mo.vstack(
            [
                mo.md("# QC diagnostics"),
                mo.ui.table(reasons),
                px.bar(
                    timeline,
                    x="day",
                    y="count",
                    color="decision",
                    title="Used and excluded images per day",
                ),
                mo.md("## Excluded sample"),
                thumbnail_grid(mo, excluded.to_dict("records")),
            ]
        )
        connection.close()
    mo.output.replace(dashboard)
    return


if __name__ == "__main__":
    app.run()
