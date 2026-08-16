import marimo

__generated_with = "0.23.15"
app = marimo.App(width="full")


@app.cell
def _():
    import marimo as mo

    return (mo,)


@app.cell
def _(mo):
    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt

    from analysis.notebook_common import rows, thumbnail_grid
    from voyager_flyby import config

    values = rows(
        """
        SELECT c.*, i.image_time
        FROM image_cog AS c
        JOIN image_metadata AS i USING (product_id)
        ORDER BY i.image_time, c.product_id
        """
    )
    valid = [
        item
        for item in values
        if item["cog_row"] is not None and item["image_time"] is not None
    ]
    if not valid:
        dashboard = mo.md(
            "# Center-of-gravity diagnostics\n\nNo valid CoG rows are available. "
            "Run `inv cog` first."
        )
    else:
        numeric_times = mdates.date2num([item["image_time"] for item in valid])
        figure_position, position_axes = plt.subplots(1, 2, figsize=(14, 5))
        scatter = position_axes[0].scatter(
            [item["cog_col"] for item in valid],
            [item["cog_row"] for item in valid],
            c=numeric_times,
            s=8,
        )
        position_axes[0].invert_yaxis()
        position_axes[0].set_xlabel("column")
        position_axes[0].set_ylabel("row")
        position_axes[0].set_title("CoG position colored by time")
        figure_position.colorbar(scatter, ax=position_axes[0], label="date")
        position_axes[1].plot(
            [item["image_time"] for item in valid],
            [item["cog_row"] for item in valid],
            label="row",
        )
        position_axes[1].plot(
            [item["image_time"] for item in valid],
            [item["cog_col"] for item in valid],
            label="column",
        )
        position_axes[1].legend()
        position_axes[1].set_title("CoG coordinates over time")
        figure_position.tight_layout()

        figure_diagnostics, diagnostic_axes = plt.subplots(2, 1, figsize=(14, 7))
        diagnostic_axes[0].plot(
            [item["image_time"] for item in valid],
            [item["cog_spread_px"] for item in valid],
        )
        diagnostic_axes[0].set_title("Weighted RMS spread")
        diagnostic_axes[0].set_ylabel("pixels")
        diagnostic_axes[1].plot(
            [item["image_time"] for item in valid],
            [item["cog_edge_dist_px"] for item in valid],
        )
        diagnostic_axes[1].set_title("Distance from CoG to nearest edge")
        diagnostic_axes[1].set_ylabel("pixels")
        figure_diagnostics.tight_layout()

        if len(valid) <= config.NOTEBOOK_SAMPLE_SIZE:
            sample = valid
        else:
            indices = [
                round(index * (len(valid) - 1) / (config.NOTEBOOK_SAMPLE_SIZE - 1))
                for index in range(config.NOTEBOOK_SAMPLE_SIZE)
            ]
            sample = [valid[index] for index in indices]
        figure_sample = thumbnail_grid(
            sample,
            point=lambda item: (item["cog_row"], item["cog_col"]),
            title=lambda item: (
                f"{item['product_id']}\n"
                f"r={item['cog_row']:.1f}, c={item['cog_col']:.1f}"
            ),
        )
        dashboard = mo.vstack(
            [
                mo.md("# Center-of-gravity diagnostics"),
                figure_position,
                figure_diagnostics,
                mo.md("## Timeline sample with CoG overlay"),
                figure_sample,
            ]
        )
    dashboard
    return


if __name__ == "__main__":
    app.run()
