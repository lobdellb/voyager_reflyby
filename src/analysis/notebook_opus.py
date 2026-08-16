import marimo

__generated_with = "0.23.15"
app = marimo.App(width="full")


@app.cell
def _():
    import sqlite3

    import marimo as mo
    import matplotlib.pyplot as plt

    from voyager_flyby import config

    return config, mo, plt, sqlite3


@app.cell
def _(config, sqlite3):
    database = sqlite3.connect(config.DB_PATH)
    database.row_factory = sqlite3.Row
    try:
        geometry = [
            dict(row)
            for row in database.execute(
                "SELECT * FROM opus_geometry ORDER BY product_id"
            )
        ]
        coverage = dict(
            database.execute(
                """
                SELECT
                    COUNT(*) AS metadata_count,
                    COUNT(opus_geometry.product_id) AS matched_count
                FROM image_metadata
                LEFT JOIN opus_geometry USING (product_id)
                """
            ).fetchone()
        )
    except sqlite3.OperationalError:
        geometry, coverage = [], {}
    database.close()
    return coverage, geometry


@app.cell
def _(coverage, geometry, mo, plt):
    fields = [
        ("phase_angle_deg", "Phase angle"),
        ("sub_spacecraft_latitude_deg", "Sub-spacecraft latitude"),
        ("ring_intercept_distance_km", "Ring-center distance"),
    ]
    if not geometry:
        view = mo.md("# OPUS diagnostics\n\nNo OPUS rows exist. Run `inv opus`.")
    else:
        distributions, axes = plt.subplots(1, 3, figsize=(13, 3))
        for axis, (field, title) in zip(axes, fields, strict=True):
            values = [row[field] for row in geometry if row[field] is not None]
            axis.hist(values, bins=30)
            axis.set_title(title)
        distributions.tight_layout()
        view = mo.vstack(
            [
                mo.md(
                    "# OPUS diagnostics\n\n"
                    "PVL `C…_GEOMED.IMG` identifiers are queried as "
                    "`vg-iss-1-s-c…`. Values below use OPUS's Saturn surface "
                    "center/sub-observer keys and ring-center-distance key."
                ),
                mo.ui.table(
                    [{k: v for k, v in geometry[0].items() if k != "opus_json"}]
                ),
                distributions,
                mo.ui.table([coverage]),
            ]
        )
    view
    return


if __name__ == "__main__":
    app.run()
