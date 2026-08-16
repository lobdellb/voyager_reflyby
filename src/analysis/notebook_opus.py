import marimo

__generated_with = "0.23.15"
app = marimo.App(width="full")


@app.cell
def _():
    import marimo as mo
    import plotly.express as px

    from analysis.common import frame, missing_stage, open_readonly, table_exists

    connection = open_readonly()
    if connection is None or not table_exists(connection, "opus_geometry"):
        dashboard = missing_stage(mo, "opus")
    else:
        geometry = frame(
            connection,
            """
            SELECT product_id, phase_angle_deg,
                   sub_spacecraft_latitude_deg,
                   sub_spacecraft_longitude_deg,
                   ring_intercept_distance_km
            FROM opus_geometry ORDER BY product_id
            """,
        )
        coverage = frame(
            connection,
            """
            SELECT CASE WHEN o.product_id IS NULL THEN 'without OPUS'
                        ELSE 'with OPUS' END AS coverage,
                   COUNT(*) AS count
            FROM image_metadata AS m
            LEFT JOIN opus_geometry AS o USING (product_id)
            GROUP BY coverage
            """,
        )
        plots = [
            px.histogram(geometry, x=column, title=column)
            for column in (
                "phase_angle_deg",
                "sub_spacecraft_latitude_deg",
                "ring_intercept_distance_km",
            )
        ]
        dashboard = mo.vstack(
            [
                mo.md("# OPUS diagnostics"),
                mo.md(
                    "Current fields: Saturn center phase angle, sub-observer "
                    "planetographic latitude, sub-observer IAU west longitude, "
                    "and ring-center distance."
                ),
                mo.md("## Example geometry row"),
                mo.ui.table(geometry.head(1)),
                mo.hstack(plots),
                px.bar(
                    coverage,
                    x="coverage",
                    y="count",
                    title="Metadata coverage",
                ),
            ]
        )
        connection.close()
    mo.output.replace(dashboard)
    return


if __name__ == "__main__":
    app.run()
