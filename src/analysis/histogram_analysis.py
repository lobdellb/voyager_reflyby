import marimo

__generated_with = "0.14.16"
app = marimo.App(width="medium")


@app.cell
def _():
    import sqlite3
    import json
    import numpy as np
    import matplotlib.pyplot as plt
    from pathlib import Path
    return Path, json, np, plt, sqlite3


@app.cell
def _(Path, json, np, sqlite3):
    # Load data
    try:
        _root = Path(__file__).resolve().parent.parent.parent
    except NameError:
        _root = Path.cwd().parent.parent if Path.cwd().name == "analysis" else Path.cwd()
    conn = sqlite3.connect(str(_root / "data/cache/voyager_cache.sqlite"))
    cursor = conn.cursor()

    # We only care about images where Saturn was detected
    cursor.execute("""
        SELECT img_member, region, histogram 
        FROM image_histograms 
        WHERE is_saturn_detected = 1
    """)
    rows = cursor.fetchall()
    conn.close()

    _saturn_hists_list = []
    _not_saturn_hists_list = []

    for _, region, hist_str in rows:
        hist = np.array(json.loads(hist_str), dtype=float)
        total_pixels = np.sum(hist)

        # Normalize by total pixels observed
        if total_pixels > 0:
            hist_norm = hist / total_pixels
        else:
            hist_norm = hist

        if region == 'saturn':
            _saturn_hists_list.append(hist_norm)
        elif region == 'not_saturn':
            _not_saturn_hists_list.append(hist_norm)

    saturn_hists = np.array(_saturn_hists_list)
    not_saturn_hists = np.array(_not_saturn_hists_list)
    return not_saturn_hists, saturn_hists


@app.cell
def _(not_saturn_hists, np, saturn_hists):
    # Compute mean and standard deviation
    if len(saturn_hists) > 0:
        saturn_avg = np.mean(saturn_hists, axis=0)
        saturn_std = np.std(saturn_hists, axis=0)
    else:
        saturn_avg = np.zeros(256)
        saturn_std = np.zeros(256)

    if len(not_saturn_hists) > 0:
        not_saturn_avg = np.mean(not_saturn_hists, axis=0)
        not_saturn_std = np.std(not_saturn_hists, axis=0)
    else:
        not_saturn_avg = np.zeros(256)
        not_saturn_std = np.zeros(256)
    return not_saturn_avg, not_saturn_std, saturn_avg, saturn_std


@app.cell
def _(not_saturn_avg, not_saturn_std, np, plt, saturn_avg, saturn_std):
    # Create the visual plots
    bins = np.arange(256)

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(15, 6))

    # Plot Saturn Region Histogram
    ax1.semilogy(bins, saturn_avg, color='orange', label='Average Count')
    ax1.fill_between(
        bins,
        np.maximum(saturn_avg - saturn_std, 0),
        saturn_avg + saturn_std,
        color='orange',
        alpha=0.3,
        label='Std Dev'
    )
    ax1.set_title('Normalized Histogram - Saturn Region')
    ax1.set_xlabel('Pixel Value (8-bit)')
    ax1.set_ylabel('Normalized Count')
    ax1.grid(True, alpha=0.3)
    ax1.legend()

    # Plot Not Saturn Region Histogram
    ax2.semilogy(bins, not_saturn_avg, color='blue', label='Average Count')
    ax2.fill_between(
        bins,
        np.maximum(not_saturn_avg - not_saturn_std, 0),
        not_saturn_avg + not_saturn_std,
        color='blue',
        alpha=0.3,
        label='Std Dev'
    )
    ax2.set_title('Normalized Histogram - Non-Saturn Region')
    ax2.set_xlabel('Pixel Value (8-bit)')
    ax2.set_ylabel('Normalized Count')
    # ax2.grid(True, alpha=0.3)
    ax2.legend()

    # plt.tight_layout()
    fig
    return


@app.cell
def _(not_saturn_hists, np, plt, saturn_hists):
    # Select 5 evenly spaced images
    num_hists = len(saturn_hists)

    how_many = 20

    if num_hists == 0:
        fig2, _ax = plt.subplots()
        _ax.text(0.5, 0.5, "No histogram data available", ha='center', va='center', transform=_ax.transAxes)
    else:
        indices = np.linspace(0, num_hists - 1, how_many, dtype=int)

        fig2, axes = plt.subplots(10, 2, figsize=(10, 30))
        bins2 = np.arange(256)

        for i, idx in enumerate(indices):
            row = int(i / 2)
            col = i % 2
            ax = axes[row][col]
            sat_hist = saturn_hists[idx]
            nsat_hist = not_saturn_hists[idx]
            ax.loglog(bins2, sat_hist, color='orange', label='Saturn')
            ax.loglog(bins2, nsat_hist, color='blue', label='Not Saturn')
            ax.set_xlim([0, 125])

    fig2
    return


@app.cell
def _():
    return


if __name__ == "__main__":
    app.run()
