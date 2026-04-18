import marimo

__generated_with = "0.14.16"
app = marimo.App(width="medium")


@app.cell
def _():
    import marimo as mo
    mo.md(
        """
        # Temporal Centering Diagnostics

        This notebook analyzes the frame-by-frame shifts applied during the refined temporal stabilization stage.
        """
    )
    return (mo,)


@app.cell
def _():
    import json
    import pandas as pd
    import altair as alt
    from pathlib import Path
    return Path, alt, json, pd


@app.cell
def _(Path, json, mo, pd):
    try:
        _root = Path(__file__).resolve().parent.parent.parent
    except NameError:
        _root = Path.cwd().parent.parent if Path.cwd().name == "analysis" else Path.cwd()
    data_file = _root / "data/temporal_diagnostics/temporal_trajectory.json"
    if data_file.exists():
        with open(data_file, "r") as f:
            raw_data = json.load(f)
        df = pd.DataFrame(raw_data)

        # Calculate total shift magnitude if not present
        if not df.empty and 'dx' in df.columns:
            import numpy as np
            df['shift_magnitude'] = np.sqrt(df['dx']**2 + df['dy']**2)

        data_status = mo.md(f"Successfully loaded `{len(df)}` records from `{data_file}`")
    else:
        df = pd.DataFrame()
        data_status = mo.callout(f"File not found: `{data_file}`", kind="danger")

    data_status
    return df, np


@app.cell
def _(alt, df):
    # Plot Trajectories
    _chart = None
    if not df.empty:
        base = alt.Chart(df).encode(
            x=alt.X('frame_idx:Q', title="Frame Index")
        ).properties(width=800, height=300)

        # Coarse vs Refined X
        x_coarse = base.mark_line(color='blue', opacity=0.5).encode(
            y=alt.Y('coarse_cx:Q', title="X Center Coordinate")
        )
        x_refined = base.mark_line(color='orange').encode(
            y=alt.Y('refined_cx:Q')
        )
        x_chart = (x_coarse + x_refined).properties(title="Coarse vs Refined X Coordinate")

        # Coarse vs Refined Y
        y_coarse = base.mark_line(color='blue', opacity=0.5).encode(
            y=alt.Y('coarse_cy:Q', title="Y Center Coordinate")
        )
        y_refined = base.mark_line(color='orange').encode(
            y=alt.Y('refined_cy:Q')
        )
        y_chart = (y_coarse + y_refined).properties(title="Coarse vs Refined Y Coordinate")

        _chart = x_chart & y_chart
    _chart
    return


@app.cell
def _(alt, df):
    # Plot applied DX and DY
    _chart = None
    if not df.empty:
        base2 = alt.Chart(df).encode(
            x=alt.X('frame_idx:Q', title="Frame Index")
        ).properties(width=800, height=200)

        dx_chart = base2.mark_line(color='purple').encode(
            y=alt.Y('dx:Q', title="Delta X (pixels)")
        ).properties(title="Applied dx correction")

        dy_chart = base2.mark_line(color='green').encode(
            y=alt.Y('dy:Q', title="Delta Y (pixels)")
        ).properties(title="Applied dy correction")

        _chart = dx_chart & dy_chart
    _chart
    return


@app.cell
def _():
    return


@app.cell
def _(alt, df):
    # Plot Phase Correlation Score
    _chart = None
    if not df.empty and 'score' in df.columns:
        _chart = alt.Chart(df).mark_point(opacity=0.3, size=20, color='teal').encode(
            x=alt.X('frame_idx:Q', title="Frame Index"),
            y=alt.Y('score:Q', title="Phase Correlation Score")
        ).properties(width=800, height=250, title="Phase Correlation Registration Confidence")
    _chart
    return


@app.cell
def _(alt, df):
    # Plot Registration Accepted
    _chart = None
    if not df.empty:
        df_accepted = df.copy()
        df_accepted['accepted_num'] = df_accepted['accepted'].astype(int)

        _chart = alt.Chart(df_accepted).mark_tick(thickness=2).encode(
            x=alt.X('frame_idx:Q', title="Frame Index"),
            y=alt.Y('accepted_num:Q', title="Accepted (1) or Rejected (0)", scale=alt.Scale(domain=[-0.5, 1.5])),
            color=alt.Color('accepted:N', scale=alt.Scale(domain=[True, False], range=['green', 'red']))
        ).properties(width=800, height=150, title="Registration Acceptance Gate")

    _chart
    return


@app.cell
def _(df):
    df
    return


@app.cell
def _(df):
    ( df.score > 0.1 ).sum() / len( df.score )
    return


@app.cell
def _(df, np):
    from matplotlib import pyplot as plt

    counts, bin_edges = np.histogram(df.shift_magnitude, bins=30)

    plt.semilogy( bin_edges[:-1], counts, 'o-' )
    return


@app.cell
def _():
    return


if __name__ == "__main__":
    app.run()
