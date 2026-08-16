import marimo

__generated_with = "0.23.15"
app = marimo.App(width="full")


@app.cell
def _():
    import marimo as mo
    import numpy as np
    import plotly.express as px

    from analysis.common import (
        frame,
        missing_stage,
        open_readonly,
        table_exists,
        thumbnail_grid,
    )

    connection = open_readonly()
    if connection is None or not table_exists(connection, "image_cog"):
        dashboard = missing_stage(mo, "cog")
    else:
        diagnostics = frame(
            connection,
            """
            SELECT c.product_id, m.image_time, c.cog_row, c.cog_col,
                   c.cog_spread_px, c.cog_edge_dist_px
            FROM image_cog AS c
            JOIN image_metadata AS m USING (product_id)
            ORDER BY m.image_time, c.product_id
            """,
        )
        valid = diagnostics.dropna(subset=["cog_row", "cog_col"])
        sample = (
            valid.iloc[
                sorted(
                    set(
                        int(value)
                        for value in np.linspace(
                            0,
                            max(0, len(valid) - 1),
                            min(16, len(valid)),
                        )
                    )
                )
            ]
            if not valid.empty
            else valid
        )
        dashboard = mo.vstack(
            [
                mo.md("# Center-of-gravity diagnostics"),
                px.scatter(
                    valid,
                    x="cog_col",
                    y="cog_row",
                    color="image_time",
                    title="CoG image coordinates over time",
                ),
                mo.hstack(
                    [
                        px.line(
                            valid,
                            x="image_time",
                            y="cog_row",
                            title="CoG row",
                        ),
                        px.line(
                            valid,
                            x="image_time",
                            y="cog_col",
                            title="CoG column",
                        ),
                    ]
                ),
                mo.hstack(
                    [
                        px.line(
                            valid,
                            x="image_time",
                            y="cog_spread_px",
                            title="Weighted RMS spread",
                        ),
                        px.line(
                            valid,
                            x="image_time",
                            y="cog_edge_dist_px",
                            title="Centroid edge distance",
                        ),
                    ]
                ),
                mo.md("## Timeline sample with CoG overlay"),
                thumbnail_grid(
                    mo,
                    sample.to_dict("records"),
                    cog_overlay=True,
                ),
            ]
        )
        connection.close()
    mo.output.replace(dashboard)
    return


if __name__ == "__main__":
    app.run()
