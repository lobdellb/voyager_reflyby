import marimo

__generated_with = "0.23.13"
app = marimo.App(width="medium")


@app.cell
def _():
    import marimo as mo
    import pandas as pd
    import plotly.express as px

    from voyager_flyby import db

    conn = db.connect()
    mo.md(
        "# OPUS geometry diagnostics\n\n"
        "Column ↔ OPUS field mapping (verified against live responses): "
        "`phase_angle_deg` ← `SURFACEGEOsaturn_phase1`, "
        "`sub_spacecraft_latitude_deg` ← `SURFACEGEOsaturn_subobserverplanetographiclatitude1`, "
        "`sub_spacecraft_longitude_deg` ← `SURFACEGEOsaturn_subobserverIAUlongitude1`, "
        "`ring_intercept_distance_km` ← `RINGGEOringcenterdistance1`."
    )
    return conn, mo, pd, px


@app.cell
def _(conn, mo, pd):
    df_example = pd.read_sql_query(
        "SELECT product_id, phase_angle_deg, sub_spacecraft_latitude_deg,"
        " sub_spacecraft_longitude_deg, ring_intercept_distance_km"
        " FROM opus_geometry WHERE phase_angle_deg IS NOT NULL LIMIT 1",
        conn,
    )
    mo.vstack([mo.md("## One example opus_geometry row"), df_example.T])
    return


@app.cell
def _(conn, pd, px):
    df_phase = pd.read_sql_query(
        "SELECT phase_angle_deg FROM opus_geometry WHERE phase_angle_deg IS NOT NULL", conn
    )
    px.histogram(df_phase, x="phase_angle_deg", nbins=60, title="Phase angle distribution (deg)")
    return


@app.cell
def _(conn, pd, px):
    df_lat = pd.read_sql_query(
        "SELECT sub_spacecraft_latitude_deg FROM opus_geometry"
        " WHERE sub_spacecraft_latitude_deg IS NOT NULL",
        conn,
    )
    px.histogram(
        df_lat,
        x="sub_spacecraft_latitude_deg",
        nbins=60,
        title="Sub-spacecraft latitude distribution (deg)",
    )
    return


@app.cell
def _(conn, pd, px):
    df_ring = pd.read_sql_query(
        "SELECT ring_intercept_distance_km FROM opus_geometry"
        " WHERE ring_intercept_distance_km IS NOT NULL",
        conn,
    )
    px.histogram(
        df_ring,
        x="ring_intercept_distance_km",
        nbins=60,
        log_y=True,
        title="Ring intercept distance distribution (km)",
    )
    return


@app.cell
def _(conn, mo, pd):
    df_coverage = pd.read_sql_query(
        """
        SELECT
          COUNT(*) AS image_metadata_rows,
          SUM(o.product_id IS NOT NULL) AS with_opus_geometry,
          SUM(o.product_id IS NULL) AS without_opus_geometry
        FROM image_metadata m LEFT JOIN opus_geometry o USING (product_id)
        """,
        conn,
    )
    mo.vstack([mo.md("## Coverage: image_metadata rows with / without OPUS geometry"), df_coverage])
    return


if __name__ == "__main__":
    app.run()
