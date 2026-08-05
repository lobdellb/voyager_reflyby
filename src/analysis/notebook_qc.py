"""Marimo diagnostic notebook for the QC stage."""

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
        load_qc_diagnostics,
        load_thumbnail,
        open_readonly_database,
    )
    from voyager_flyby import config

    return (
        Path,
        alt,
        config,
        load_qc_diagnostics,
        load_thumbnail,
        mo,
        open_readonly_database,
        pd,
    )


@app.cell
def _(mo):
    mo.md("""
    # QC diagnostics

    See why ingested images were included or excluded. Reasons are counted
    independently, so one image may contribute to several exclusion bars.
    All database and image-cache access is read-only.
    """)
    return


@app.cell
def _(load_qc_diagnostics, open_readonly_database):
    qc_connection, qc_open_error = open_readonly_database()
    if qc_connection is None:
        qc_data = None
    else:
        try:
            qc_data = load_qc_diagnostics(qc_connection)
        finally:
            qc_connection.close()
    return qc_data, qc_open_error


@app.cell
def _(mo, qc_data, qc_open_error):
    qc_status = qc_open_error if qc_data is None else qc_data.message
    mo.callout(
        qc_status,
        kind=(
            "warn"
            if qc_data is None or not qc_data.available or not qc_data.total_images
            else "success"
        ),
    )
    return


@app.cell
def _(Path, config, load_thumbnail, mo):
    def qc_thumbnail_grid(samples):
        if not samples:
            return mo.callout("No excluded images are available.", kind="success")

        cards = []
        for sample in samples:
            image, error = load_thumbnail(
                sample.product_id, images_dir=Path(config.IMAGES_DIR)
            )
            reason_text = "; ".join(sample.reasons)
            caption = f"{sample.product_id} — {reason_text}"
            if error is not None:
                cards.append(mo.callout(f"{caption}\n\n{error}", kind="warn"))
            else:
                cards.append(mo.image(image, width=220, caption=caption))
        return mo.hstack(cards, justify="start", align="start", wrap=True, gap=1)

    return (qc_thumbnail_grid,)


@app.cell
def _(mo, qc_data):
    exclusion_view = (
        mo.ui.table(list(qc_data.exclusion_counts), selection=None, pagination=False)
        if qc_data is not None and qc_data.exclusion_counts
        else mo.callout("No QC decisions are available.", kind="warn")
    )
    overlap_view = (
        mo.ui.table(list(qc_data.overlap_counts), selection=None, pagination=False)
        if qc_data is not None and qc_data.overlap_counts
        else mo.callout("No explicit exclusion combinations are present.", kind="warn")
    )
    mo.vstack(
        [
            mo.md(
                """
                ## Exclusion reasons

                The first table counts each predicate independently and reports
                how many rows fail more than one predicate. The second makes the
                overlapping combinations explicit.
                """
            ),
            exclusion_view,
            mo.md("### Overlapping reason combinations"),
            overlap_view,
        ]
    )
    return


@app.cell
def _(alt, mo, pd, qc_data):
    if qc_data is None or not qc_data.daily_counts:
        qc_timeline = mo.callout(
            "No timestamped QC rows are available for the daily timeline.", kind="warn"
        )
    else:
        qc_daily_frame = pd.DataFrame(qc_data.daily_counts)
        qc_timeline = (
            alt.Chart(qc_daily_frame)
            .mark_bar()
            .encode(
                x=alt.X("image_day:T", title="UTC day"),
                y=alt.Y("image_count:Q", stack="zero", title="Images"),
                color=alt.Color("status:N", title="QC status"),
                tooltip=["image_day:T", "status:N", "image_count:Q"],
            )
            .properties(height=320, title="Used versus excluded images per day")
        )
    mo.vstack([mo.md("## QC timeline"), qc_timeline])
    return


@app.cell
def _(mo, qc_data, qc_thumbnail_grid):
    excluded_grid = qc_thumbnail_grid(
        () if qc_data is None else qc_data.excluded_samples
    )
    mo.vstack(
        [
            mo.md("## Deterministic sample of excluded images and reasons"),
            excluded_grid,
        ]
    )
    return


if __name__ == "__main__":
    app.run()
