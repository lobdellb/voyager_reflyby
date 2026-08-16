import marimo

__generated_with = "0.23.15"
app = marimo.App(width="full")


@app.cell
def _():
    import marimo as mo

    return (mo,)


@app.cell
def _(mo):
    import matplotlib.pyplot as plt

    from analysis.notebook_common import rows

    geometry = rows("SELECT * FROM opus_geometry ORDER BY product_id")
    if not geometry:
        dashboard = mo.md(
            "# OPUS diagnostics\n\nNo OPUS geometry is available. Run `inv opus` first."
        )
    else:
        columns = [
            "phase_angle_deg",
            "sub_spacecraft_latitude_deg",
            "ring_intercept_distance_km",
        ]
        figure_distributions, distribution_axes = plt.subplots(1, 3, figsize=(15, 4))
        for axis, column_name in zip(
            distribution_axes,
            columns,
            strict=True,
        ):
            values = [
                item[column_name] for item in geometry if item[column_name] is not None
            ]
            axis.hist(values, bins=min(40, max(1, len(values))))
            axis.set_title(column_name)
        figure_distributions.tight_layout()

        coverage = rows(
            """
            SELECT
              SUM(CASE WHEN o.product_id IS NOT NULL THEN 1 ELSE 0 END) AS matched,
              SUM(CASE WHEN o.product_id IS NULL THEN 1 ELSE 0 END) AS missing
            FROM image_metadata AS i
            LEFT JOIN opus_geometry AS o USING (product_id)
            """
        )
        example = {
            key: value for key, value in geometry[0].items() if key != "opus_json"
        }
        dashboard = mo.vstack(
            [
                mo.md("# OPUS diagnostics"),
                mo.md("## Example curated row"),
                mo.ui.table([example]),
                figure_distributions,
                mo.md("## Metadata coverage"),
                mo.ui.table(coverage),
            ]
        )
    dashboard
    return


if __name__ == "__main__":
    app.run()
