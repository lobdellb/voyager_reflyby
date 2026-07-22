import marimo

__generated_with = "0.13.15"
app = marimo.App(width="full")


@app.cell
def _():
    import marimo as mo
    import matplotlib.pyplot as plt

    from voyager_flyby import db

    return db, mo, plt


@app.cell
def _(db):
    connection = db.connect()
    rows = connection.execute(
        "SELECT * FROM opus_geometry ORDER BY product_id"
    ).fetchall()
    coverage = connection.execute(
        """
        SELECT COUNT(*) AS total,
               SUM(opus_geometry.product_id IS NOT NULL) AS matched
        FROM image_metadata LEFT JOIN opus_geometry USING(product_id)
        """
    ).fetchone()
    return connection, coverage, rows


@app.cell
def _(coverage, mo, rows):
    mo.vstack(
        [
            mo.md(
                r"""
                # OPUS geometry
                """
            ),
            mo.ui.table([dict(rows[0])] if rows else []),
            mo.ui.table(
                [
                    {"coverage": "matched", "count": coverage["matched"] or 0},
                    {
                        "coverage": "missing",
                        "count": coverage["total"] - (coverage["matched"] or 0),
                    },
                ]
            ),
        ]
    )
    return


@app.cell
def _(plt, rows):
    columns = (
        ("phase_angle_deg", "Phase angle"),
        ("sub_spacecraft_latitude_deg", "Sub-spacecraft latitude"),
        ("ring_intercept_distance_km", "Ring intercept distance"),
    )
    figure, axes = plt.subplots(1, 3, figsize=(14, 4))
    for axis, (column, title) in zip(axes, columns, strict=True):
        axis.hist([row[column] for row in rows if row[column] is not None], bins=30)
        axis.set_title(title)
    figure.tight_layout()
    figure  # noqa: B018
    return


if __name__ == "__main__":
    app.run()
