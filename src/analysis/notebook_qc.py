import marimo

__generated_with = "0.23.15"
app = marimo.App(width="full")


@app.cell
def _():
    import pickle
    import sqlite3
    from collections import Counter
    from pathlib import Path

    import marimo as mo
    import matplotlib.pyplot as plt

    from voyager_flyby import config

    return Counter, Path, config, mo, pickle, plt, sqlite3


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
def _(Counter, Path, config, metadata, mo, pickle, plt):
    reason_fields = {
        "hand flagged": lambda row: row["is_hand_flagged_bad"] == 1,
        "not Saturn": lambda row: row["is_saturn_target"] == 0,
        "missing time": lambda row: row["has_image_time"] == 0,
        "wrong shape": lambda row: row["is_expected_shape"] == 0,
    }

    if not metadata:
        view = mo.md("# QC diagnostics\n\nNo metadata exists. Run `inv qc`.")
    else:
        reason_counts = [
            {
                "reason": name,
                "count": sum(predicate(row) for row in metadata),
            }
            for name, predicate in reason_fields.items()
        ]
        reason_counts.append(
            {
                "reason": "multiple reasons",
                "count": sum(
                    sum(predicate(row) for predicate in reason_fields.values()) > 1
                    for row in metadata
                ),
            }
        )
        daily = Counter(
            (
                str(row["image_time"])[:10],
                "used" if row["is_used"] else "excluded",
            )
            for row in metadata
            if row["image_time"]
        )
        dates = sorted({key[0] for key in daily})
        timeline, axis = plt.subplots(figsize=(10, 3))
        used = [daily[(day, "used")] for day in dates]
        excluded = [daily[(day, "excluded")] for day in dates]
        axis.bar(dates, used, label="used")
        axis.bar(dates, excluded, bottom=used, label="excluded")
        axis.tick_params(axis="x", rotation=75)
        axis.legend()
        axis.set_title("QC outcome by day")
        timeline.tight_layout()

        excluded_rows = [row for row in metadata if row["is_used"] == 0][:16]
        thumbnails, axes = plt.subplots(4, 4, figsize=(10, 10))
        for axis, row in zip(axes.flat, excluded_rows, strict=False):
            path = Path(config.IMAGES_DIR) / f"{row['product_id']}.pkl"
            if path.is_file():
                with path.open("rb") as stream:
                    axis.imshow(pickle.load(stream), cmap="gray")
            reasons = [
                name for name, predicate in reason_fields.items() if predicate(row)
            ]
            axis.set_title(
                f"{row['product_id']}\n{', '.join(reasons)}",
                fontsize=7,
            )
            axis.axis("off")
        for axis in axes.flat[len(excluded_rows) :]:
            axis.axis("off")
        thumbnails.tight_layout()
        view = mo.vstack(
            [
                mo.md("# QC diagnostics"),
                mo.ui.table(reason_counts),
                timeline,
                thumbnails,
            ]
        )
    view
    return


if __name__ == "__main__":
    app.run()
