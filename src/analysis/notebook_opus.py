"""Marimo diagnostic notebook for OPUS geometry and match coverage."""

import marimo

__generated_with = "0.23.16"
app = marimo.App(width="full")


@app.cell
def _():
    import altair as alt
    import marimo as mo
    import pandas as pd

    from analysis.external_geometry_data import (
        load_opus_diagnostics,
        open_readonly_database,
    )

    return alt, load_opus_diagnostics, mo, open_readonly_database, pd


@app.cell
def _(mo):
    mo.md("""
    # OPUS geometry diagnostics

    Inspect the curated OPUS geometry values and verify that every ingested
    image has a matching external-metadata row. The field mapping was verified
    against the current OPUS metadata response; the full response remains in
    `opus_json` if another field needs to be investigated. This view only reads
    loaded SQLite data and never contacts OPUS.
    """)
    return


@app.cell
def _(load_opus_diagnostics, open_readonly_database):
    opus_connection, opus_open_error = open_readonly_database()
    if opus_connection is None:
        opus_data = None
    else:
        try:
            opus_data = load_opus_diagnostics(opus_connection)
        finally:
            opus_connection.close()
    return opus_data, opus_open_error


@app.cell
def _(mo, opus_data, opus_open_error):
    opus_status = opus_open_error if opus_data is None else opus_data.message
    mo.callout(
        opus_status,
        kind=(
            "success"
            if opus_data is not None
            and opus_data.geometry_count
            and opus_data.metadata_available
            else "warn"
        ),
    )
    return


@app.cell
def _(mo, opus_data):
    opus_example_view = (
        mo.ui.table([opus_data.example_row], selection=None, pagination=False)
        if opus_data is not None and opus_data.example_row is not None
        else mo.callout("No OPUS geometry row is available to inspect.", kind="warn")
    )
    mo.vstack(
        [
            mo.md(
                """
                ## Example curated geometry row

                Longitude is retained in SQLite even though the distributions
                below focus on the three fields requested for this diagnostic.
                The complete `opus_json` response is included here as the last
                column, so fields outside the curated mapping remain inspectable.
                """
            ),
            opus_example_view,
        ]
    )
    return


@app.cell
def _(alt, mo, opus_data, pd):
    def opus_histogram(column, title, axis_title):
        if opus_data is None or not opus_data.geometry_rows:
            return mo.callout(f"No values are available for {title}.", kind="warn")
        frame = pd.DataFrame(opus_data.geometry_rows)
        present = frame[frame[column].notna()]
        if present.empty:
            return mo.callout(f"Every {title} value is NULL.", kind="warn")
        return (
            alt.Chart(present)
            .mark_bar()
            .encode(
                x=alt.X(f"{column}:Q", bin=alt.Bin(maxbins=30), title=axis_title),
                y=alt.Y("count():Q", title="OPUS rows"),
                tooltip=[alt.Tooltip("count():Q", title="Rows")],
            )
            .properties(height=240, title=title)
        )

    opus_phase_view = opus_histogram(
        "phase_angle_deg", "Phase-angle distribution", "Phase angle (degrees)"
    )
    opus_latitude_view = opus_histogram(
        "sub_spacecraft_latitude_deg",
        "Sub-spacecraft latitude distribution",
        "Planetographic latitude (degrees)",
    )
    opus_ring_view = opus_histogram(
        "ring_intercept_distance_km",
        "Ring-intercept distance distribution",
        "Ring-center distance (km)",
    )
    mo.vstack(
        [
            mo.md("## Geometry distributions"),
            opus_phase_view,
            opus_latitude_view,
            opus_ring_view,
        ]
    )
    return


@app.cell
def _(alt, mo, opus_data, pd):
    if opus_data is None or not opus_data.coverage_counts:
        opus_coverage_view = mo.callout(
            "Image metadata is unavailable, so OPUS match coverage cannot be "
            "calculated.",
            kind="warn",
        )
    else:
        opus_coverage_frame = pd.DataFrame(opus_data.coverage_counts)
        opus_coverage_view = (
            alt.Chart(opus_coverage_frame)
            .mark_bar()
            .encode(
                x=alt.X("match_status:N", title=None, sort=None),
                y=alt.Y("image_count:Q", title="Ingested images"),
                color=alt.Color(
                    "match_status:N",
                    title=None,
                    scale=alt.Scale(
                        domain=["With OPUS match", "Without OPUS match"],
                        range=["#2a9d8f", "#d62828"],
                    ),
                    legend=None,
                ),
                tooltip=["match_status:N", "image_count:Q"],
            )
            .properties(height=300, title="Ingested-image OPUS match coverage")
        )
    mo.vstack(
        [
            mo.md(
                """
                ## Match coverage

                Counts use a left join from `image_metadata`, so an absent OPUS
                row remains visible rather than disappearing from the denominator.
                """
            ),
            opus_coverage_view,
        ]
    )
    return


if __name__ == "__main__":
    app.run()
