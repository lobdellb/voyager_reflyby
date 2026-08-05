"""Marimo diagnostic notebook for the ingest stage."""

import marimo

__generated_with = "0.23.16"
app = marimo.App(width="full")


@app.cell
def _():
    from pathlib import Path

    import altair as alt
    import marimo as mo
    import pandas as pd

    from analysis.ingest_qc_data import (
        load_ingest_diagnostics,
        load_thumbnail,
        open_readonly_database,
    )
    from voyager_flyby import config

    return (
        Path,
        alt,
        config,
        load_ingest_diagnostics,
        load_thumbnail,
        mo,
        open_readonly_database,
        pd,
    )


@app.cell
def _(mo):
    mo.md("""
    # Ingest diagnostics

    Inspect what the Voyager archives contained before QC makes usability
    decisions. All database and image-cache access in this notebook is
    read-only.
    """)
    return


@app.cell
def _(load_ingest_diagnostics, open_readonly_database):
    ingest_connection, ingest_open_error = open_readonly_database()
    if ingest_connection is None:
        ingest_data = None
    else:
        try:
            ingest_data = load_ingest_diagnostics(ingest_connection)
        finally:
            ingest_connection.close()
    return ingest_data, ingest_open_error


@app.cell
def _(ingest_data, ingest_open_error, mo):
    ingest_status = ingest_open_error if ingest_data is None else ingest_data.message
    mo.callout(
        ingest_status,
        kind=(
            "warn"
            if ingest_data is None
            or not ingest_data.available
            or not ingest_data.total_images
            else "success"
        ),
    )
    return


@app.cell
def _(Path, config, load_thumbnail, mo):
    def ingest_thumbnail_grid(samples):
        if not samples:
            return mo.callout("No images are available for this sample.", kind="warn")

        cards = []
        for sample in samples:
            image, error = load_thumbnail(
                sample.product_id, images_dir=Path(config.IMAGES_DIR)
            )
            caption = sample.product_id
            if sample.reasons:
                caption += " — " + "; ".join(sample.reasons)
            if error is not None:
                cards.append(mo.callout(f"{caption}\n\n{error}", kind="warn"))
            else:
                cards.append(mo.image(image, width=220, caption=caption))
        return mo.hstack(cards, justify="start", align="start", wrap=True, gap=1)

    return (ingest_thumbnail_grid,)


@app.cell
def _(alt, ingest_data, mo, pd):
    if ingest_data is None or not ingest_data.target_counts:
        target_view = mo.callout("No target counts are available.", kind="warn")
    else:
        target_frame = pd.DataFrame(ingest_data.target_counts)
        target_view = (
            alt.Chart(target_frame)
            .mark_bar()
            .encode(
                x=alt.X("image_count:Q", title="Images"),
                y=alt.Y("target_name:N", sort="-x", title="Target"),
                tooltip=["target_name:N", "image_count:Q"],
            )
            .properties(
                height=max(220, 18 * len(target_frame)), title="Images by target"
            )
        )
    mo.vstack([mo.md("## Archive categories"), target_view])
    return


@app.cell
def _(alt, ingest_data, mo, pd):
    if ingest_data is None or not ingest_data.filter_counts:
        filter_view = mo.callout("No filter counts are available.", kind="warn")
    else:
        filter_frame = pd.DataFrame(ingest_data.filter_counts)
        filter_view = (
            alt.Chart(filter_frame)
            .mark_bar()
            .encode(
                x=alt.X("image_count:Q", title="Images"),
                y=alt.Y("filter_name:N", sort="-x", title="Filter"),
                tooltip=["filter_name:N", "image_count:Q"],
            )
            .properties(
                height=max(180, 18 * len(filter_frame)), title="Images by filter"
            )
        )
    mo.vstack([filter_view])
    return


@app.cell
def _(alt, ingest_data, mo, pd):
    if ingest_data is None or not ingest_data.instrument_counts:
        instrument_view = mo.callout("No instrument counts are available.", kind="warn")
    else:
        instrument_frame = pd.DataFrame(ingest_data.instrument_counts)
        instrument_view = (
            alt.Chart(instrument_frame)
            .mark_bar()
            .encode(
                x=alt.X("image_count:Q", title="Images"),
                y=alt.Y("instrument_name:N", sort="-x", title="Instrument"),
                tooltip=["instrument_name:N", "image_count:Q"],
            )
            .properties(
                height=max(100, 42 * len(instrument_frame)),
                title="Images by ISS instrument (NA/WA sanity check)",
            )
        )
    mo.vstack([instrument_view])
    return


@app.cell
def _(ingest_data, mo):
    null_view = (
        mo.ui.table(list(ingest_data.null_counts), selection=None, pagination=False)
        if ingest_data is not None and ingest_data.null_counts
        else mo.callout(
            "No metadata rows are available for NULL analysis.", kind="warn"
        )
    )
    mo.vstack(
        [
            mo.md(
                """
                ## Metadata completeness

                `NULL` means the archive did not record a usable value; it is not
                silently replaced with an invented default.
                """
            ),
            null_view,
        ]
    )
    return


@app.cell
def _(config, ingest_data, mo):
    dimension_view = (
        mo.ui.table(
            list(ingest_data.dimension_counts), selection=None, pagination=False
        )
        if ingest_data is not None and ingest_data.dimension_counts
        else mo.callout("No decoded dimensions are available.", kind="warn")
    )
    unexpected_view = (
        mo.ui.table(
            list(ingest_data.unexpected_shapes), selection=None, pagination=False
        )
        if ingest_data is not None and ingest_data.unexpected_shapes
        else mo.callout(
            f"No rows differ from the expected {tuple(config.INGEST_EXPECTED_SHAPE)} "
            "shape.",
            kind="success"
            if ingest_data is not None and ingest_data.total_images
            else "warn",
        )
    )
    mo.vstack(
        [
            mo.md(
                """
                ## Decoded image dimensions

                VICAR dimensions describe the bytes actually decoded. Unexpected
                rows also show the PDS-label dimensions preserved in `pvl_json`,
                making label-versus-data disagreements explicit.
                """
            ),
            dimension_view,
            mo.md("### Unexpected-shape detail"),
            unexpected_view,
        ]
    )
    return


@app.cell
def _(alt, ingest_data, mo, pd):
    if ingest_data is None or not ingest_data.daily_counts:
        ingest_timeline = mo.callout(
            "No timestamped images are available for the daily timeline.", kind="warn"
        )
    else:
        ingest_daily_frame = pd.DataFrame(ingest_data.daily_counts)
        ingest_timeline = (
            alt.Chart(ingest_daily_frame)
            .mark_bar()
            .encode(
                x=alt.X("image_day:T", title="UTC day"),
                y=alt.Y("image_count:Q", title="Images"),
                tooltip=["image_day:T", "image_count:Q"],
            )
            .properties(height=300, title="Image count per day")
        )
    mo.vstack([mo.md("## Ingest timeline"), ingest_timeline])
    return


@app.cell
def _(ingest_data, ingest_thumbnail_grid, mo):
    random_grid = ingest_thumbnail_grid(
        () if ingest_data is None else ingest_data.random_samples
    )
    mo.vstack(
        [
            mo.md("## Deterministic random sample (up to 16 images)"),
            random_grid,
        ]
    )
    return


@app.cell
def _(ingest_data, ingest_thumbnail_grid, mo):
    approach_grid = ingest_thumbnail_grid(
        () if ingest_data is None else ingest_data.closest_approach_samples
    )
    mo.vstack(
        [
            mo.md(
                """
                ## Images nearest Saturn closest approach (up to 16)

                Ordered by absolute timestamp distance from Voyager 1's
                1980-11-12 23:46 UTC closest approach.
                """
            ),
            approach_grid,
        ]
    )
    return


if __name__ == "__main__":
    app.run()
