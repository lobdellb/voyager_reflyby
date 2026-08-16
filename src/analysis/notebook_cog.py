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

    return Path, config, mo, pickle, plt, sqlite3


@app.cell
def _(config, sqlite3):
    database = sqlite3.connect(config.DB_PATH)
    database.row_factory = sqlite3.Row
    try:
        rows = [
            dict(row)
            for row in database.execute(
                """
                SELECT
                    image_metadata.product_id,
                    image_metadata.image_time,
                    image_cog.*
                FROM image_metadata
                JOIN image_cog USING (product_id)
                ORDER BY image_time, image_metadata.product_id
                """
            )
        ]
    except sqlite3.OperationalError:
        rows = []
    database.close()
    return (rows,)


@app.cell
def _(Path, config, mo, pickle, plt, rows):
    valid = [row for row in rows if row["cog_row"] is not None]
    if not valid:
        view = mo.md("# CoG diagnostics\n\nNo valid CoG rows exist. Run `inv cog`.")
    else:
        positions, axis = plt.subplots(figsize=(6, 6))
        colors = range(len(valid))
        axis.scatter(
            [row["cog_col"] for row in valid],
            [row["cog_row"] for row in valid],
            c=colors,
            s=8,
        )
        axis.invert_yaxis()
        axis.set_title("CoG position colored by time")

        timelines, axes = plt.subplots(4, 1, figsize=(11, 9))
        fields = [
            ("cog_row", "CoG row"),
            ("cog_col", "CoG column"),
            ("cog_spread_px", "Weighted RMS spread"),
            ("cog_edge_dist_px", "Distance to edge"),
        ]
        times = [row["image_time"] for row in valid]
        for axis, (field, title) in zip(axes, fields, strict=True):
            axis.plot(times, [row[field] for row in valid])
            axis.set_title(title)
        timelines.tight_layout()

        samples = valid[:: max(1, len(valid) // 16)][:16]
        thumbnails, axes = plt.subplots(4, 4, figsize=(10, 10))
        for axis, row in zip(axes.flat, samples, strict=False):
            path = Path(config.IMAGES_DIR) / f"{row['product_id']}.pkl"
            if path.is_file():
                with path.open("rb") as stream:
                    axis.imshow(pickle.load(stream), cmap="gray")
                axis.scatter(
                    [row["cog_col"]],
                    [row["cog_row"]],
                    color="red",
                    s=12,
                )
            axis.set_title(row["product_id"], fontsize=7)
            axis.axis("off")
        for axis in axes.flat[len(samples) :]:
            axis.axis("off")
        thumbnails.tight_layout()
        view = mo.vstack(
            [
                mo.md("# Center-of-gravity diagnostics"),
                positions,
                timelines,
                thumbnails,
            ]
        )
    view
    return


if __name__ == "__main__":
    app.run()
