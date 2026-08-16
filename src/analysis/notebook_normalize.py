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

    import matplotlib.pyplot as plt

    from analysis.notebook_common import rows, thumbnail_grid
    from voyager_flyby import config
    from voyager_flyby.stages.normalize import apply_rescale

    values = rows(
        """
        SELECT h.product_id, h.p01, h.p99, i.image_time
        FROM histogram_norm AS h
        JOIN image_metadata AS i USING (product_id)
        ORDER BY i.image_time, h.product_id
        """
    )
    if not values:
        dashboard = mo.md(
            "# Normalize diagnostics\n\nNo thresholds are available. "
            "Run `inv normalize` first."
        )
    else:
        figure_scatter, scatter_axes = plt.subplots(2, 1, figsize=(14, 7))
        times = [item["image_time"] for item in values]
        scatter_axes[0].scatter(
            times,
            [item["p99"] for item in values],
            s=6,
        )
        scatter_axes[0].set_ylabel("p99")
        scatter_axes[0].set_title("Upper threshold over time")
        scatter_axes[1].scatter(
            times,
            [item["p99"] - item["p01"] for item in values],
            s=6,
        )
        scatter_axes[1].set_ylabel("p99 - p01")
        scatter_axes[1].set_title("Normalization range over time")
        figure_scatter.tight_layout()

        sample = random.Random(0).sample(
            values,
            min(config.NOTEBOOK_SAMPLE_SIZE // 2, len(values)),
        )
        paired = []
        for item in sample:
            paired.append({**item, "view": "raw"})
            paired.append({**item, "view": "rescaled"})

        def transform(image, item):
            if item["view"] == "raw":
                return image
            return apply_rescale(image, item["p01"], item["p99"])

        figure_comparison = thumbnail_grid(
            paired,
            columns=4,
            transform=transform,
            title=lambda item: (
                f"{item['product_id']} {item['view']}\n"
                f"({item['p01']:.2f}, {item['p99']:.2f})"
            ),
        )
        dashboard = mo.vstack(
            [
                mo.md("# Normalize diagnostics"),
                figure_scatter,
                mo.md("## Raw and rescaled image pairs"),
                figure_comparison,
            ]
        )
    dashboard
    return


if __name__ == "__main__":
    app.run()
