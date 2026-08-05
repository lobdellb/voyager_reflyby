"""Marimo diagnostic notebook for stored normalization thresholds."""

import marimo

__generated_with = "0.23.16"
app = marimo.App(width="full")


@app.cell
def _():
    from pathlib import Path

    import altair as alt
    import marimo as mo
    import pandas as pd

    from analysis.image_metrics_data import (
        load_normalization_diagnostics,
        load_normalization_pair,
        open_readonly_database,
    )
    from voyager_flyby import config

    return (
        Path,
        alt,
        config,
        load_normalization_diagnostics,
        load_normalization_pair,
        mo,
        open_readonly_database,
        pd,
    )


@app.cell
def _(mo):
    mo.md("""
    # Normalization diagnostics

    Inspect the stored low/high percentile thresholds and their measured range
    over time. Rescaled examples are computed from the source pickle only when
    this view renders; the notebook never writes derived images or changes
    pipeline state.
    """)
    return


@app.cell
def _(load_normalization_diagnostics, open_readonly_database):
    normalize_connection, normalize_open_error = open_readonly_database()
    if normalize_connection is None:
        normalize_data = None
    else:
        try:
            normalize_data = load_normalization_diagnostics(normalize_connection)
        finally:
            normalize_connection.close()
    return normalize_data, normalize_open_error


@app.cell
def _(mo, normalize_data, normalize_open_error):
    normalize_status = (
        normalize_open_error if normalize_data is None else normalize_data.message
    )
    mo.callout(
        normalize_status,
        kind=(
            "success"
            if normalize_data is not None and normalize_data.available
            else "warn"
        ),
    )
    return


@app.cell
def _(alt, mo, normalize_data, pd):
    normalize_timed_rows = (
        []
        if normalize_data is None
        else [
            row
            for row in normalize_data.threshold_rows
            if row["image_time"] is not None
        ]
    )
    if not normalize_timed_rows:
        normalize_p99_view = mo.callout(
            "No timestamped normalization rows are available for the p99 timeline.",
            kind="warn",
        )
    else:
        normalize_p99_frame = pd.DataFrame(normalize_timed_rows)
        normalize_p99_view = (
            alt.Chart(normalize_p99_frame)
            .mark_circle(size=35, opacity=0.65)
            .encode(
                x=alt.X("image_time:T", title="UTC image time"),
                y=alt.Y("p99:Q", title="Upper threshold (p99)"),
                tooltip=[
                    "product_id:N",
                    alt.Tooltip("image_time:T", title="UTC image time"),
                    alt.Tooltip("p01:Q", format=".4g"),
                    alt.Tooltip("p99:Q", format=".4g"),
                ],
            )
            .properties(height=320, title="p99 over image time")
            .interactive()
        )
    mo.vstack([mo.md("## Upper-threshold timeline"), normalize_p99_view])
    return


@app.cell
def _(alt, mo, normalize_data, pd):
    normalize_range_rows = (
        []
        if normalize_data is None
        else [
            row
            for row in normalize_data.threshold_rows
            if row["image_time"] is not None
        ]
    )
    if not normalize_range_rows:
        normalize_range_view = mo.callout(
            "No timestamped normalization rows are available for the range timeline.",
            kind="warn",
        )
    else:
        normalize_range_frame = pd.DataFrame(normalize_range_rows)
        normalize_range_view = (
            alt.Chart(normalize_range_frame)
            .mark_circle(size=35, opacity=0.65, color="#2a9d8f")
            .encode(
                x=alt.X("image_time:T", title="UTC image time"),
                y=alt.Y("threshold_range:Q", title="p99 − p01"),
                tooltip=[
                    "product_id:N",
                    alt.Tooltip("image_time:T", title="UTC image time"),
                    alt.Tooltip("threshold_range:Q", title="p99 − p01", format=".4g"),
                ],
            )
            .properties(height=320, title="Normalization threshold range")
            .interactive()
        )
    mo.vstack(
        [
            mo.md(
                """
                ## Threshold-range timeline

                Equal thresholds remain visible as a measured zero range. A
                display using such a row renders black instead of dividing by
                zero.
                """
            ),
            normalize_range_view,
        ]
    )
    return


@app.cell
def _(Path, config, load_normalization_pair, mo, normalize_data):
    if normalize_data is None or not normalize_data.samples:
        normalize_examples_view = mo.callout(
            "No normalization rows are available for image examples.", kind="warn"
        )
    else:
        normalize_example_cards = []
        for normalize_sample in normalize_data.samples:
            normalize_raw_image, normalize_rescaled_image, normalize_image_error = (
                load_normalization_pair(
                    normalize_sample, images_dir=Path(config.IMAGES_DIR)
                )
            )
            normalize_caption = (
                f"{normalize_sample.product_id} — "
                f"p01={normalize_sample.p01:.4g}, p99={normalize_sample.p99:.4g}"
            )
            if normalize_image_error is not None:
                normalize_example_cards.append(
                    mo.callout(
                        f"{normalize_caption}\n\n{normalize_image_error}", kind="warn"
                    )
                )
            else:
                normalize_example_cards.append(
                    mo.vstack(
                        [
                            mo.md(f"**{normalize_caption}**"),
                            mo.hstack(
                                [
                                    mo.image(
                                        normalize_raw_image,
                                        width=260,
                                        caption="Raw sample values (clipped to 0–255)",
                                    ),
                                    mo.image(
                                        normalize_rescaled_image,
                                        width=260,
                                        caption="Stored thresholds applied on demand",
                                    ),
                                ],
                                justify="start",
                                align="start",
                                gap=1,
                            ),
                        ]
                    )
                )
        normalize_examples_view = mo.vstack(normalize_example_cards, gap=2)
    mo.vstack(
        [
            mo.md("## Deterministic raw-versus-rescaled examples"),
            normalize_examples_view,
        ]
    )
    return


if __name__ == "__main__":
    app.run()
