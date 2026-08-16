import marimo

__generated_with = "0.23.15"
app = marimo.App(width="full")


@app.cell
def _():
    import json
    import pickle
    import sqlite3
    from collections import Counter
    from pathlib import Path

    import marimo as mo
    import matplotlib.pyplot as plt
    import numpy as np

    from voyager_flyby import config

    return Counter, Path, config, json, mo, np, pickle, plt, sqlite3


@app.cell
def _(config, sqlite3):
    database = sqlite3.connect(config.DB_PATH)
    database.row_factory = sqlite3.Row
    try:
        metadata = [
            dict(row)
            for row in database.execute(
                "SELECT * FROM image_metadata ORDER BY image_time, product_id"
            )
        ]
    except sqlite3.OperationalError:
        metadata = []
    database.close()
    return (metadata,)


@app.cell
def _(Counter, Path, config, json, metadata, mo, np, pickle, plt):
    def bar_chart(field, title):
        counts = Counter(row[field] or "<NULL>" for row in metadata)
        figure, axis = plt.subplots(figsize=(9, 3))
        axis.bar(range(len(counts)), counts.values())
        axis.set_xticks(range(len(counts)), counts, rotation=75, ha="right")
        axis.set_title(title)
        figure.tight_layout()
        return figure

    def thumbnails(rows, title):
        chosen = rows[:16]
        figure, axes = plt.subplots(4, 4, figsize=(10, 10))
        for axis, row in zip(axes.flat, chosen, strict=False):
            path = Path(config.IMAGES_DIR) / f"{row['product_id']}.pkl"
            if path.is_file():
                with path.open("rb") as stream:
                    axis.imshow(pickle.load(stream), cmap="gray")
            axis.set_title(row["product_id"], fontsize=7)
            axis.axis("off")
        for axis in axes.flat[len(chosen) :]:
            axis.axis("off")
        figure.suptitle(title)
        figure.tight_layout()
        return figure

    if not metadata:
        view = mo.md(
            "# Ingest diagnostics\n\nNo `image_metadata` rows exist. Run `inv ingest`."
        )
    else:
        null_counts = [
            {
                "column": column,
                "null_count": sum(row[column] is None for row in metadata),
            }
            for column in metadata[0]
        ]
        shape_counts = Counter(
            (row["image_lines"], row["image_line_samples"]) for row in metadata
        )
        shape_table = [
            {"lines": shape[0], "samples": shape[1], "count": count}
            for shape, count in sorted(shape_counts.items())
        ]
        unexpected = []
        for row in metadata:
            if (
                row["image_lines"],
                row["image_line_samples"],
            ) != config.INGEST_EXPECTED_SHAPE:
                parsed = json.loads(row["pvl_json"])
                image_label = parsed.get("IMAGE", {})
                unexpected.append(
                    {
                        "product_id": row["product_id"],
                        "actual_lines": row["image_lines"],
                        "actual_samples": row["image_line_samples"],
                        "label_lines": image_label.get("LINES"),
                        "label_samples": image_label.get("LINE_SAMPLES"),
                    }
                )
        daily = Counter(
            str(row["image_time"])[:10]
            for row in metadata
            if row["image_time"] is not None
        )
        timeline, axis = plt.subplots(figsize=(10, 3))
        axis.bar(sorted(daily), [daily[key] for key in sorted(daily)])
        axis.tick_params(axis="x", rotation=75)
        axis.set_title("Image count per day")
        timeline.tight_layout()
        random_rows = list(
            np.random.default_rng(0).choice(
                metadata,
                size=min(16, len(metadata)),
                replace=False,
            )
        )
        closest = sorted(
            metadata,
            key=lambda row: (
                abs(
                    np.datetime64(str(row["image_time"])[:19])
                    - np.datetime64("1980-11-12")
                )
                if row["image_time"]
                else np.timedelta64(99999, "D")
            ),
        )
        view = mo.vstack(
            [
                mo.md("# Ingest diagnostics"),
                bar_chart("target_name", "Products by target"),
                bar_chart("filter_name", "Products by filter"),
                bar_chart("instrument_name", "Products by instrument"),
                mo.md("## Missing metadata"),
                mo.ui.table(null_counts),
                mo.md("## Decoded shapes"),
                mo.ui.table(shape_table),
                mo.ui.table(unexpected),
                timeline,
                thumbnails(random_rows, "Deterministic random sample"),
                thumbnails(closest, "Nearest to closest approach"),
            ]
        )
    view
    return


if __name__ == "__main__":
    app.run()
