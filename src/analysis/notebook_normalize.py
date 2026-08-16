import marimo

__generated_with = "0.23.15"
app = marimo.App(width="full")


@app.cell
def _():
    import pickle
    import sqlite3
    from pathlib import Path

    import marimo as mo
    import matplotlib.pyplot as plt

    from voyager_flyby import config
    from voyager_flyby.stages.normalize import rescale_uint8

    return Path, config, mo, pickle, plt, rescale_uint8, sqlite3


@app.cell
def _(config, sqlite3):
    database = sqlite3.connect(config.DB_PATH)
    database.row_factory = sqlite3.Row
    try:
        rows = [
            dict(row)
            for row in database.execute(
                """
                SELECT product_id, image_time, p01, p99
                FROM image_metadata
                JOIN histogram_norm USING (product_id)
                ORDER BY image_time, product_id
                """
            )
        ]
    except sqlite3.OperationalError:
        rows = []
    database.close()
    return (rows,)


@app.cell
def _(Path, config, mo, pickle, plt, rescale_uint8, rows):
    if not rows:
        view = mo.md(
            "# Normalization diagnostics\n\nNo thresholds exist. Run `inv normalize`."
        )
    else:
        timelines, axes = plt.subplots(2, 1, figsize=(11, 6))
        times = [row["image_time"] for row in rows]
        axes[0].scatter(times, [row["p99"] for row in rows], s=5)
        axes[0].set_title("p99 over time")
        axes[1].scatter(
            times,
            [row["p99"] - row["p01"] for row in rows],
            s=5,
        )
        axes[1].set_title("p99 - p01 over time")
        timelines.tight_layout()

        samples = rows[:: max(1, len(rows) // 4)][:4]
        comparison, axes = plt.subplots(len(samples), 2, figsize=(8, 3 * len(samples)))
        if len(samples) == 1:
            axes = [axes]
        for pair, row in zip(axes, samples, strict=True):
            path = Path(config.IMAGES_DIR) / f"{row['product_id']}.pkl"
            with path.open("rb") as stream:
                image = pickle.load(stream)
            pair[0].imshow(image, cmap="gray")
            pair[0].set_title(f"{row['product_id']} raw")
            pair[1].imshow(
                rescale_uint8(image, row["p01"], row["p99"]),
                cmap="gray",
            )
            pair[1].set_title(f"p01={row['p01']:.2f}, p99={row['p99']:.2f}")
            pair[0].axis("off")
            pair[1].axis("off")
        comparison.tight_layout()
        view = mo.vstack([mo.md("# Normalization diagnostics"), timelines, comparison])
    view
    return


if __name__ == "__main__":
    app.run()
