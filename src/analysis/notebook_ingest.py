import marimo

__generated_with = "0.23.15"
app = marimo.App(width="full")


@app.cell
def _():
    import marimo as mo

    return (mo,)


@app.cell
def _(mo):
    import random
    from datetime import UTC

    import matplotlib.pyplot as plt

    from analysis.notebook_common import pds_dimensions, rows, thumbnail_grid
    from voyager_flyby import config

    metadata = rows("SELECT * FROM image_metadata ORDER BY product_id")
    if not metadata:
        dashboard = mo.md(
            "# Ingest diagnostics\n\nNo `image_metadata` rows are available. "
            "Run `inv ingest` first."
        )
    else:
        figure_counts, count_axes = plt.subplots(1, 3, figsize=(16, 4))
        for count_axis, column_name in zip(
            count_axes,
            ("target_name", "filter_name", "instrument_name"),
            strict=True,
        ):
            grouped = rows(
                f"""
                SELECT COALESCE({column_name}, '<NULL>') AS value, COUNT(*) AS count
                FROM image_metadata GROUP BY {column_name} ORDER BY count DESC
                """
            )
            count_axis.bar(
                range(len(grouped)),
                [item["count"] for item in grouped],
            )
            count_axis.set_xticks(
                range(len(grouped)),
                [item["value"] for item in grouped],
                rotation=75,
                ha="right",
            )
            count_axis.set_title(f"Count by {column_name}")
        figure_counts.tight_layout()

        nullable_columns = [
            "image_id",
            "target_name",
            "filter_name",
            "image_time",
            "exposure_duration",
            "scan_mode_id",
            "gain_mode_id",
            "edit_mode_id",
            "image_lines",
            "image_line_samples",
        ]
        null_table = [
            {
                "column": column_name,
                "null_count": sum(item[column_name] is None for item in metadata),
            }
            for column_name in nullable_columns
        ]
        shape_table = rows(
            """
            SELECT image_lines, image_line_samples, COUNT(*) AS count
            FROM image_metadata
            GROUP BY image_lines, image_line_samples
            ORDER BY count DESC
            """
        )
        wrong_shape = []
        for item in metadata:
            actual = (item["image_lines"], item["image_line_samples"])
            if actual != tuple(config.INGEST_EXPECTED_SHAPE):
                pds_lines, pds_samples = pds_dimensions(item["pvl_json"])
                wrong_shape.append(
                    {
                        "product_id": item["product_id"],
                        "actual_lines": actual[0],
                        "actual_samples": actual[1],
                        "pds_lines": pds_lines,
                        "pds_samples": pds_samples,
                    }
                )

        daily = rows(
            """
            SELECT date(image_time) AS day, COUNT(*) AS count
            FROM image_metadata
            WHERE image_time IS NOT NULL
            GROUP BY date(image_time)
            ORDER BY day
            """
        )
        figure_timeline, timeline_axis = plt.subplots(figsize=(14, 4))
        timeline_axis.bar(
            [item["day"] for item in daily],
            [item["count"] for item in daily],
        )
        timeline_axis.tick_params(axis="x", rotation=75)
        timeline_axis.set_title("Images per day")
        figure_timeline.tight_layout()

        rng = random.Random(0)
        random_records = rng.sample(
            metadata,
            min(config.NOTEBOOK_SAMPLE_SIZE, len(metadata)),
        )
        figure_random = thumbnail_grid(random_records)

        horizon_minimum = rows(
            """
            SELECT time
            FROM horizons_state
            ORDER BY x_km*x_km + y_km*y_km + z_km*z_km
            LIMIT 1
            """
        )
        if horizon_minimum:
            reference = horizon_minimum[0]["time"]
        else:
            reference = (
                config.CAMERA_SWITCH_START
                + (config.CAMERA_SWITCH_END - config.CAMERA_SWITCH_START) / 2
            )
        timed = [item for item in metadata if item["image_time"] is not None]
        timed.sort(
            key=lambda item: abs(
                (
                    item["image_time"].astimezone(UTC) - reference.astimezone(UTC)
                ).total_seconds()
            )
        )
        figure_close = thumbnail_grid(
            timed[: config.NOTEBOOK_SAMPLE_SIZE],
            title=lambda item: (
                f"{item['product_id']}\n{item['image_time'].isoformat()}"
            ),
        )
        dashboard = mo.vstack(
            [
                mo.md("# Ingest diagnostics"),
                figure_counts,
                mo.md("## Missing values"),
                mo.ui.table(null_table),
                mo.md("## Decoded shapes"),
                mo.ui.table(shape_table),
                mo.md("### Unexpected shapes: actual VICAR vs PDS label"),
                mo.ui.table(wrong_shape),
                figure_timeline,
                mo.md("## Deterministic random sample"),
                figure_random,
                mo.md("## Frames nearest closest approach"),
                figure_close,
            ]
        )
    dashboard
    return


if __name__ == "__main__":
    app.run()
