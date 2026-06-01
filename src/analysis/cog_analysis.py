import marimo

__generated_with = "0.23.8"
app = marimo.App(width="medium")


@app.cell
def _():
    import sqlite3
    import pandas as pd
    import numpy as np
    import matplotlib.pyplot as plt
    from datetime import datetime
    from pathlib import Path

    return Path, datetime, np, pd, plt, sqlite3


@app.cell
def _(Path, datetime, np, pd, sqlite3):
    try:
        _root = Path(__file__).resolve().parent.parent.parent
    except NameError:
        _root = Path.cwd().parent.parent if Path.cwd().name == "analysis" else Path.cwd()

    conn = sqlite3.connect(str(_root / "data/cache/voyager_cache.sqlite"))
    query = """
        SELECT
            m.start_time,
            a.cog_x,
            a.cog_y,
            a.cog_std
        FROM image_metadata m
        LEFT JOIN image_analysis a USING(img_member)
        WHERE m.is_target = 1
          AND a.cog_x IS NOT NULL
          AND (a.flagged_bad IS NULL OR a.flagged_bad = 0)
        ORDER BY m.start_time ASC
    """
    df = pd.read_sql_query(query, conn)
    conn.close()

    def _parse_date(d_str):
        if not isinstance(d_str, str):
            return pd.NaT
        if d_str.endswith('Z'):
            d_str = d_str[:-1] + '+00:00'
        try:
            return datetime.fromisoformat(d_str)
        except Exception:
            return pd.NaT

    df['date'] = df['start_time'].apply(_parse_date)
    df = df.dropna(subset=['date']).sort_values('date').reset_index(drop=True)
    df['frame_index'] = df.index

    # Exclude sentinel rows (dark/blank frames stored as -1)
    df_valid = df[(df['cog_x'] >= 0) & (df['cog_y'] >= 0)].copy()
    df_valid['cog_magnitude'] = np.sqrt(df_valid['cog_x'] ** 2 + df_valid['cog_y'] ** 2)

    print(f"Total frames: {len(df)}  |  Valid COG frames: {len(df_valid)}")
    return (df_valid,)


@app.cell
def _(df_valid, np, plt):
    fig, ax = plt.subplots(figsize=(14, 6))

    color_mag = '#1f77b4'
    color_std = '#ff7f0e'

    ax.scatter(
        df_valid['frame_index'], df_valid['cog_magnitude'],
        s=4, color=color_mag, alpha=0.6, label='COG magnitude (px)',
    )
    ax.scatter(
        df_valid['frame_index'], df_valid['cog_std'],
        s=4, color=color_std, alpha=0.6, label='COG std (px)',
    )

    # Choose ~10 evenly-spaced sample rows for tick positions
    n_ticks = 10
    sample_rows = np.linspace(0, len(df_valid) - 1, n_ticks, dtype=int)
    tick_positions = df_valid['frame_index'].iloc[sample_rows].values
    tick_date_labels = df_valid['date'].iloc[sample_rows].dt.strftime('%Y-%m-%d').values

    # Bottom X axis: dates
    ax.set_xticks(tick_positions)
    ax.set_xticklabels(tick_date_labels, rotation=30, ha='right')
    ax.set_xlabel("Date")
    ax.set_xlim(df_valid['frame_index'].iloc[0], df_valid['frame_index'].iloc[-1])

    # ax.set_ylim([-100,5000])

    # Top X axis: image numbers
    ax_top = ax.secondary_xaxis('top')
    ax_top.set_xticks(tick_positions)
    ax_top.set_xticklabels([str(v) for v in tick_positions])
    ax_top.set_xlabel("Image number")

    ax.set_ylabel("Pixels")
    ax.set_title("COG centroid magnitude and pixel spread over time")
    ax.legend(loc='upper left')
    ax.grid(True, alpha=0.3)
    fig.tight_layout()
    fig
    return


@app.cell
def _():
    return


if __name__ == "__main__":
    app.run()
