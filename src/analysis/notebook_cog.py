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
        SELECT image_metadata.image_time, image_cog.*
        FROM image_cog JOIN image_metadata USING(product_id)
        ORDER BY image_time, product_id
        """
    ).fetchall()
    valid = [row for row in rows if row["cog_row"] is not None]
    return connection, rows, valid


@app.cell
def _(mo):
    mo.md(
        r"""
# Center of gravity
"""
    )
    return


@app.cell
def _(plt, valid):
    _figure, _axes = plt.subplots(2, 2, figsize=(14, 10))
    _color = [row["image_time"].timestamp() for row in valid]
    _axes[0, 0].scatter(
        [row["cog_col"] for row in valid],
        [row["cog_row"] for row in valid],
        c=_color,
        s=5,
    )
    _axes[0, 0].invert_yaxis()
    _axes[0, 0].set_title("CoG path")
    for _column, _label in (("cog_row", "row"), ("cog_col", "column")):
        _axes[0, 1].plot(
            [row["image_time"] for row in valid],
            [row[_column] for row in valid],
            label=_label,
        )
    _axes[0, 1].legend()
    _axes[1, 0].plot(
        [row["image_time"] for row in valid],
        [row["cog_spread_px"] for row in valid],
    )
    _axes[1, 0].set_title("Spread")
    _axes[1, 1].plot(
        [row["image_time"] for row in valid],
        [row["cog_edge_dist_px"] for row in valid],
    )
    _axes[1, 1].set_title("Edge distance")
    _figure.tight_layout()
    _figure  # noqa: B018
    return


@app.cell
def _(images, plt, valid):
    _selected = valid[:: max(1, len(valid) // 16)][:16]
    _figure, _axes = plt.subplots(4, 4, figsize=(10, 10))
    for _axis in _axes.flat:
        _axis.axis("off")
    for _axis, _row in zip(_axes.flat, _selected, strict=False):
        _axis.imshow(images.load(_row["product_id"]), cmap="gray")
        _axis.scatter([_row["cog_col"]], [_row["cog_row"]], c="red", s=12)
        _axis.set_title(_row["product_id"], fontsize=7)
    _figure.tight_layout()
    _figure  # noqa: B018
    return


if __name__ == "__main__":
    app.run()
