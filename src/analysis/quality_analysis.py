import marimo

__generated_with = "0.22.4"
app = marimo.App(width="medium")


@app.cell
def _():
    import marimo as mo
    import sqlite3
    import pandas as pd
    import json
    import matplotlib.pyplot as plt

    return json, mo, pd, plt, sqlite3


@app.cell
def _(json, pd, sqlite3):
    from pathlib import Path
    try:
        _root = Path(__file__).resolve().parent.parent.parent
    except NameError:
        _root = Path.cwd().parent.parent if Path.cwd().name == "analysis" else Path.cwd()
    conn = sqlite3.connect(str(_root / "data/cache/voyager_cache.sqlite"))
    df = pd.read_sql(
        "SELECT m.*, a.* FROM image_metadata m LEFT JOIN image_analysis a USING(img_member)",
        conn
    )
    df = df.loc[:, ~df.columns.duplicated()].copy()

    def parse_reasons(x):
        if not x or pd.isna(x):
            return []
        try:
            return json.loads(x)
        except Exception:
            return []

    df['reasons'] = df['quality_reasons'].apply(parse_reasons)
    df['num_flags'] = df['reasons'].apply(len)

    all_reasons = []
    for r_list in df['reasons']:
        all_reasons.extend(r_list)

    reason_counts = pd.Series(all_reasons).value_counts()
    flag_counts = df['num_flags'].value_counts().sort_index()
    return df, flag_counts, reason_counts


@app.cell
def _(mo, reason_counts):
    mo.md(f"""
    ### Most Common Quality Reasons\n\nTotal images with at least one flag: {len(reason_counts)}
    """)
    return


@app.cell
def _(plt, reason_counts):
    fig1, ax1 = plt.subplots(figsize=(10, 6))
    if not reason_counts.empty:
        reason_counts.plot(kind='bar', ax=ax1, color='lightcoral', edgecolor='black')
    ax1.set_title("Frequency of Specific Quality Reasons")
    ax1.set_ylabel("Count")
    ax1.set_xlabel("Reason")
    plt.xticks(rotation=45, ha='right')
    plt.tight_layout()
    fig1
    return


@app.cell
def _(flag_counts, plt):
    fig2, ax2 = plt.subplots(figsize=(8, 5))
    flag_counts.plot(kind='bar', ax=ax2, color='skyblue', edgecolor='black')
    ax2.set_title("Distribution of Number of Flags per Image")
    ax2.set_ylabel("Number of Images")
    ax2.set_xlabel("Number of Flags")

    # Adding value labels on top of bars
    for i, v in enumerate(flag_counts):
        ax2.text(i, v + (flag_counts.max() * 0.01), str(v), ha='center')

    plt.xticks(rotation=0)
    plt.tight_layout()
    fig2
    return


@app.cell
def _(mo):
    mo.md("""
    ### Distributions of Continuous Quality Metrics
    """)
    return


@app.cell
def _(df, plt):
    metrics = [
        'quality_row_structure_z',
        'quality_row_jump_max',
        'quality_row_jump_count',
        'quality_global_std',
        'quality_robust_range',
        'quality_high_clip_frac',
        'quality_low_clip_frac',
        'quality_bright_frac',
        'quality_background_bright_frac',
        'quality_saturn_robust_range'
    ]

    available_metrics = [m for m in metrics if m in df.columns]

    fig3, axes = plt.subplots(nrows=5, ncols=2, figsize=(14, 20))
    axes = axes.flatten()

    for i2, metric in enumerate(available_metrics):
        if i2 < len(axes):
            data = df[metric].dropna()
            if not data.empty:
                axes[i2].hist(data, bins=50, color='mediumseagreen', edgecolor='black', alpha=0.7)
            axes[i2].set_title(metric)
            axes[i2].set_ylabel('Count')

    for j in range(len(available_metrics), len(axes)):
        axes[j].set_visible(False)

    plt.tight_layout()
    fig3
    return


@app.cell
def _(mo):
    mo.md("""
    ### Directory-based Conditional Densities (Good vs Bad)
    """)
    return


@app.cell
def _(pd):
    import os
    import glob
    import cv2
    from voyager_flyby.flaw_detection import extract_frame_metrics

    def process_dir(d, label):
        records = []
        for f in glob.glob(os.path.join(d, "*.png")):
            img = cv2.imread(f, cv2.IMREAD_ANYDEPTH)
            if img is None:
                continue
            metrics = extract_frame_metrics(img)
            metrics['source_dir'] = label
            metrics['filename'] = os.path.basename(f)
            records.append(metrics)
        return records

    good_records = process_dir("/home/lobdellb/garbage/saturn_goods", "good")
    bad_records = process_dir("/home/lobdellb/garbage/saturn_fails", "bad")

    df_eval = pd.DataFrame(good_records + bad_records)
    return (df_eval,)


@app.cell
def _(df_eval, plt):
    eval_metrics = [
        'row_jump_max',
        'global_std',
        'robust_range',
        'high_clip_frac',
        'low_clip_frac',
        'bright_frac'
    ]
    available_eval_metrics = [m for m in eval_metrics if m in df_eval.columns]

    fig4, axes2 = plt.subplots(nrows=3, ncols=2, figsize=(14, 12))
    axes2 = axes2.flatten()

    for _i, metric2 in enumerate(available_eval_metrics):
        if _i < len(axes2):
            good_data = df_eval[df_eval['source_dir'] == 'good'][metric2].dropna()
            bad_data = df_eval[df_eval['source_dir'] == 'bad'][metric2].dropna()

            axes2[_i].hist(good_data, bins=30, alpha=0.5, label='Good', color='green', density=True)
            axes2[_i].hist(bad_data, bins=30, alpha=0.5, label='Bad', color='red', density=True)

            axes2[_i].set_title(metric2)
            axes2[_i].legend()

    for _j in range(len(available_eval_metrics), len(axes2)):
        axes2[_j].set_visible(False)

    plt.tight_layout()
    fig4
    return


@app.cell
def _():
    print("done")
    return


@app.cell
def _():
    return


@app.cell
def _():
    return


if __name__ == "__main__":
    app.run()
