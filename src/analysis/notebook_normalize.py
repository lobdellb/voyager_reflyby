import marimo

__generated_with = "0.13.15"
app = marimo.App(width="full")


@app.cell
def _():
    import marimo as mo
    import matplotlib.pyplot as plt

    from voyager_flyby import db, images

    return db, images, mo, plt


@app.cell
def _(db):
    connection = db.connect()
    rows = connection.execute(
        """
        SELECT image_metadata.image_time, histogram_norm.*
        FROM histogram_norm JOIN image_metadata USING(product_id)
        ORDER BY image_time, product_id
        """
    ).fetchall()
    return connection, rows


@app.cell
def _(mo):
    mo.md(
        r"""
# Histogram normalization
"""
    )
    return


@app.cell
def _(plt, rows):
    _figure, _axes = plt.subplots(1, 2, figsize=(14, 4))
    _axes[0].scatter(
        [row["image_time"] for row in rows], [row["p99"] for row in rows], s=5
    )
    _axes[0].set_title("p99")
    _axes[1].scatter(
        [row["image_time"] for row in rows],
        [row["p99"] - row["p01"] for row in rows],
        s=5,
    )
    _axes[1].set_title("p99 - p01")
    _figure.tight_layout()
    _figure  # noqa: B018
    return


@app.cell
def _(images, plt, rows):
    _selected = rows[:: max(1, len(rows) // 4)][:4]
    _figure, _axes = plt.subplots(
        len(_selected) or 1, 2, figsize=(8, 3 * max(1, len(_selected)))
    )
    _axes = _axes.reshape(-1, 2)
    for _axis in _axes.flat:
        _axis.axis("off")
    for _row_axes, _row in zip(_axes, _selected, strict=False):
        _raw = images.load(_row["product_id"])
        _row_axes[0].imshow(_raw, cmap="gray")
        _row_axes[1].imshow(images.rescale(_raw, _row["p01"], _row["p99"]), cmap="gray")
        _row_axes[0].set_title(_row["product_id"])
        _row_axes[1].set_title(f"({_row['p01']:.2f}, {_row['p99']:.2f})")
    _figure.tight_layout()
    _figure  # noqa: B018
    return


if __name__ == "__main__":
    app.run()
