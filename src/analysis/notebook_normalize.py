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
    if connection is None or not table_exists(connection, "histogram_norm"):
        dashboard = missing_stage(mo, "normalize")
    else:
        thresholds = frame(
            connection,
            """
            SELECT n.product_id, m.image_time, n.p01, n.p99,
                   n.p99 - n.p01 AS range
            FROM histogram_norm AS n
            JOIN image_metadata AS m USING (product_id)
            ORDER BY m.image_time, n.product_id
            """,
        )
        sample = (
            thresholds.iloc[
                sorted(
                    set(
                        int(value)
                        for value in __import__("numpy").linspace(
                            0,
                            max(0, len(thresholds) - 1),
                            min(8, len(thresholds)),
                        )
                    )
                )
            ].copy()
            if not thresholds.empty
            else thresholds
        )
        sample["caption"] = sample.apply(
            lambda row: (
                f"{row['product_id']} — p01={row['p01']:.3g}, p99={row['p99']:.3g}"
            ),
            axis=1,
        )
        dashboard = mo.vstack(
            [
                mo.md("# Normalization diagnostics"),
                mo.hstack(
                    [
                        px.scatter(
                            thresholds,
                            x="image_time",
                            y="p99",
                            title="p99 over time",
                        ),
                        px.scatter(
                            thresholds,
                            x="image_time",
                            y="range",
                            title="p99 − p01 over time",
                        ),
                    ]
                ),
                mo.md("## Raw and normalized sample"),
                thumbnail_grid(
                    mo,
                    sample.to_dict("records"),
                    compare_raw=True,
                ),
            ]
        )
        connection.close()
    mo.output.replace(dashboard)
    return


if __name__ == "__main__":
    app.run()
