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
    from voyager_flyby import config

    connection = open_readonly()
    if connection is None or not table_exists(connection, "image_metadata"):
        dashboard = missing_stage(mo, "ingest")
    else:
        targets = frame(
            connection,
            """
            SELECT COALESCE(target_name, '<NULL>') AS target_name, COUNT(*) AS count
            FROM image_metadata GROUP BY target_name ORDER BY count DESC
            """,
        )
        filters = frame(
            connection,
            """
            SELECT COALESCE(filter_name, '<NULL>') AS filter_name, COUNT(*) AS count
            FROM image_metadata GROUP BY filter_name ORDER BY count DESC
            """,
        )
        instruments = frame(
            connection,
            """
            SELECT instrument_name, COUNT(*) AS count
            FROM image_metadata GROUP BY instrument_name ORDER BY count DESC
            """,
        )
        nulls = (
            frame(
                connection,
                """
            SELECT
              SUM(image_id IS NULL) AS image_id,
              SUM(target_name IS NULL) AS target_name,
              SUM(filter_name IS NULL) AS filter_name,
              SUM(image_time IS NULL) AS image_time,
              SUM(exposure_duration IS NULL) AS exposure_duration,
              SUM(scan_mode_id IS NULL) AS scan_mode_id,
              SUM(gain_mode_id IS NULL) AS gain_mode_id,
              SUM(edit_mode_id IS NULL) AS edit_mode_id,
              SUM(image_lines IS NULL) AS image_lines,
              SUM(image_line_samples IS NULL) AS image_line_samples
            FROM image_metadata
            """,
            )
            .T.reset_index(names="column")
            .rename(columns={0: "null_count"})
        )
        shapes = frame(
            connection,
            """
            SELECT image_lines, image_line_samples, COUNT(*) AS count
            FROM image_metadata
            GROUP BY image_lines, image_line_samples
            ORDER BY count DESC
            """,
        )
        mismatches = frame(
            connection,
            """
            SELECT product_id, image_lines, image_line_samples,
                   json_extract(pvl_json, '$.IMAGE.LINES') AS label_lines,
                   json_extract(pvl_json, '$.IMAGE.LINE_SAMPLES') AS label_samples
            FROM image_metadata
            WHERE image_lines != ? OR image_line_samples != ?
            ORDER BY product_id
            """,
            config.INGEST_EXPECTED_SHAPE,
        )
        timeline = frame(
            connection,
            """
            SELECT DATE(image_time) AS day, COUNT(*) AS count
            FROM image_metadata WHERE image_time IS NOT NULL
            GROUP BY day ORDER BY day
            """,
        )
        all_images = frame(
            connection,
            "SELECT product_id FROM image_metadata ORDER BY product_id",
        )
        random_records = (
            all_images.sample(
                n=min(16, len(all_images)),
                random_state=1980,
            ).to_dict("records")
            if not all_images.empty
            else []
        )
        if table_exists(connection, "horizons_state"):
            closest = connection.execute(
                """
                SELECT time FROM horizons_state
                ORDER BY (x_km*x_km + y_km*y_km + z_km*z_km)
                LIMIT 1
                """
            ).fetchone()
            closest_time = (
                closest["time"] if closest else config.SATURN_CLOSEST_APPROACH
            )
        else:
            closest_time = config.SATURN_CLOSEST_APPROACH
        near = frame(
            connection,
            """
            SELECT product_id FROM image_metadata
            WHERE image_time IS NOT NULL
            ORDER BY ABS(julianday(image_time) - julianday(?)), product_id
            LIMIT 16
            """,
            (closest_time,),
        )
        dashboard = mo.vstack(
            [
                mo.md("# Ingest diagnostics"),
                mo.hstack(
                    [
                        px.bar(targets, x="target_name", y="count", title="Targets"),
                        px.bar(filters, x="filter_name", y="count", title="Filters"),
                        px.bar(
                            instruments,
                            x="instrument_name",
                            y="count",
                            title="Instruments",
                        ),
                    ]
                ),
                mo.md("## Missing values"),
                mo.ui.table(nulls),
                mo.md("## Decoded shapes"),
                mo.hstack([mo.ui.table(shapes), mo.ui.table(mismatches)]),
                px.bar(timeline, x="day", y="count", title="Images per day"),
                mo.md("## Deterministic random sample"),
                thumbnail_grid(mo, random_records),
                mo.md(f"## Near closest approach ({closest_time})"),
                thumbnail_grid(mo, near.to_dict("records")),
            ]
        )
        connection.close()
    mo.output.replace(dashboard)
    return


if __name__ == "__main__":
    app.run()
