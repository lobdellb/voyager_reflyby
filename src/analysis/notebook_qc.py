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
        "SELECT * FROM image_metadata ORDER BY image_time, product_id"
    ).fetchall()
    return connection, rows


@app.cell
def _(mo):
    mo.md(
        r"""
# Quality control
"""
    )
    return


@app.cell
def _(mo, rows):
    mo.ui.table(
        [
            {
                "reason": "hand flagged",
                "count": sum(row["is_hand_flagged_bad"] == 1 for row in rows),
            },
            {
                "reason": "not Saturn",
                "count": sum(row["is_saturn_target"] == 0 for row in rows),
            },
        ]
    )
    return


@app.cell
def _(plt, rows):
    _daily = {}
    for _row in rows:
        _key = _row["image_time"].date()
        _daily.setdefault(_key, [0, 0])[int(_row["is_used"] == 1)] += 1
    _dates = sorted(_daily)
    _excluded = [_daily[_date][0] for _date in _dates]
    _used = [_daily[_date][1] for _date in _dates]
    _figure, _axis = plt.subplots(figsize=(14, 4))
    _axis.bar(_dates, _excluded, label="excluded")
    _axis.bar(_dates, _used, bottom=_excluded, label="used")
    _axis.legend()
    _figure.tight_layout()
    _figure  # noqa: B018
    return


@app.cell
def _(images, plt, rows):
    _selected = [_row for _row in rows if _row["is_used"] == 0][:16]
    _figure, _axes = plt.subplots(4, 4, figsize=(10, 10))
    for _axis in _axes.flat:
        _axis.axis("off")
    for _axis, _row in zip(_axes.flat, _selected, strict=False):
        _axis.imshow(images.load(_row["product_id"]), cmap="gray")
        _reason = "bad" if _row["is_hand_flagged_bad"] else "not Saturn"
        _axis.set_title(f"{_row['product_id']}\n{_reason}", fontsize=7)
    _figure.tight_layout()
    _figure  # noqa: B018
    return


if __name__ == "__main__":
    app.run()
