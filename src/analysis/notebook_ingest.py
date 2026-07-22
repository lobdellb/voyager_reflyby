import marimo

__generated_with = "0.13.15"
app = marimo.App(width="full")


@app.cell
def _():
    import random

    import marimo as mo
    import matplotlib.pyplot as plt

    from voyager_flyby import db, images

    return db, images, mo, plt, random


@app.cell
def _(db):
    connection = db.connect()
    rows = connection.execute(
        "SELECT * FROM image_metadata ORDER BY image_time, product_id"
    ).fetchall()
    return connection, rows


@app.cell
def _(mo):
    mo.md(
        r"""
# Ingest
"""
    )
    return


@app.cell
def _(plt, rows):
    _figure, _axes = plt.subplots(2, 2, figsize=(14, 8))
    for _axis, _column, _title in (
        (_axes[0, 0], "target_name", "Target"),
        (_axes[0, 1], "filter_name", "Filter"),
        (_axes[1, 0], "instrument_name", "Instrument"),
    ):
        _counts = {}
        for _row in rows:
            _counts[_row[_column]] = _counts.get(_row[_column], 0) + 1
        _axis.bar(_counts, _counts.values())
        _axis.set_title(_title)
        _axis.tick_params(axis="x", rotation=45)
    _days = {}
    for _row in rows:
        _day = _row["image_time"].date()
        _days[_day] = _days.get(_day, 0) + 1
    _axes[1, 1].bar(_days, _days.values())
    _axes[1, 1].set_title("Images per day")
    _figure.tight_layout()
    _figure  # noqa: B018
    return


@app.cell
def _(images, plt, random, rows):
    _random_rows = random.Random(0).sample(rows, min(16, len(rows)))
    _encounter = sorted(
        rows,
        key=lambda row: abs(row["image_time"].date().toordinal() - 726779),
    )[:16]
    for _title, _selected in (
        ("Random", _random_rows),
        ("Closest approach", _encounter),
    ):
        _figure, _axes = plt.subplots(4, 4, figsize=(10, 10))
        for _axis in _axes.flat:
            _axis.axis("off")
        for _axis, _row in zip(_axes.flat, _selected, strict=False):
            _axis.imshow(images.load(_row["product_id"]), cmap="gray")
            _axis.set_title(_row["product_id"], fontsize=7)
        _figure.suptitle(_title)
        _figure.tight_layout()
        _figure  # noqa: B018
    return


if __name__ == "__main__":
    app.run()
