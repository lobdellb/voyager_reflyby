import marimo

__generated_with = "0.1.0"
app = marimo.App(width="medium")


@app.cell
def __():
    import sqlite3

    import marimo as mo
    import matplotlib.pyplot as plt
    import pandas as pd

    import voyager_flyby.config as config

    return config, marimo, mo, pd, plt, sqlite3


@app.cell
def __(config, mo, sqlite3):
    mo.md("# OPUS Geometry Diagnostics")
    conn = sqlite3.connect(config.DB_PATH)
    return (conn,)


@app.cell
def __(conn, mo, pd):
    df_opus = pd.read_sql_query("SELECT * FROM opus_geometry", conn)
    mo.md(f"Loaded **{len(df_opus)}** rows from `opus_geometry`.")
    return (df_opus,)


@app.cell
def __(df_opus, mo):
    mo.md("### Example OPUS Geometry Row")
    if not df_opus.empty:
        example_row = df_opus.iloc[0].to_frame().T
        example_table = mo.ui.table(example_row)
    else:
        example_table = "No data loaded in `opus_geometry` table."
    example_table
    return example_row, example_table


@app.cell
def __(df_opus, mo, plt):
    # Distribution plots
    if not df_opus.empty:
        fig, axes = plt.subplots(1, 3, figsize=(12, 3.5))

        # Phase Angle
        df_opus["phase_angle_deg"].dropna().plot(kind="hist", bins=20, ax=axes[0], color="#a1887f")
        axes[0].set_title("Phase Angle (deg)")
        axes[0].set_xlabel("Degrees")

        # Sub Spacecraft Latitude
        df_opus["sub_spacecraft_latitude_deg"].dropna().plot(
            kind="hist", bins=20, ax=axes[1], color="#90a4ae"
        )
        axes[1].set_title("Sub spacecraft Lat (deg)")
        axes[1].set_xlabel("Degrees")

        # Ring Intercept Distance
        df_opus["ring_intercept_distance_km"].dropna().plot(
            kind="hist", bins=20, ax=axes[2], color="#d4e157"
        )
        axes[2].set_title("Ring Intercept Dist (km)")
        axes[2].set_xlabel("Kilometers")

        plt.tight_layout()
        dist_plots = mo.as_html(fig)
        plt.close()
    else:
        dist_plots = "No data to plot."
    dist_plots
    return dist_plots, fig, axes


@app.cell
def __(conn, mo, pd):
    # Coverage check: count of image_metadata rows with vs without a matching opus_geometry row
    df_coverage = pd.read_sql_query(
        """
        SELECT m.product_id, m.is_used, o.product_id AS opus_pid
        FROM image_metadata m
        LEFT JOIN opus_geometry o ON m.product_id = o.product_id
        """,
        conn,
    )

    total_used = (df_coverage["is_used"] == 1).sum()
    used_with_opus = ((df_coverage["is_used"] == 1) & df_coverage["opus_pid"].notnull()).sum()
    used_missing_opus = ((df_coverage["is_used"] == 1) & df_coverage["opus_pid"].isnull()).sum()

    coverage_summary = pd.DataFrame(
        {
            "Status": ["Used with OPUS", "Used missing OPUS", "Total Used"],
            "Count": [used_with_opus, used_missing_opus, total_used],
        }
    )

    mo.md(f"### Coverage Check (Used Saturn Targets)\n{mo.ui.table(coverage_summary)}")
    return coverage_summary, df_coverage, total_used, used_missing_opus, used_with_opus


if __name__ == "__main__":
    app.run()
