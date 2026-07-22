import marimo

__generated_with = "0.1.0"
app = marimo.App(width="medium")


@app.cell
def __():
    import base64
    import io
    import os
    import pickle
    import sqlite3

    import marimo as mo
    import matplotlib.pyplot as plt
    import numpy as np
    import pandas as pd
    from PIL import Image

    import voyager_flyby.config as config

    return base64, config, io, marimo, mo, np, os, pd, pickle, plt, sqlite3, Image


@app.cell
def __(config, mo, sqlite3):
    mo.md("# QC Diagnostics")
    conn = sqlite3.connect(config.DB_PATH)
    return (conn,)


@app.cell
def __(conn, mo, pd):
    df_meta = pd.read_sql_query("SELECT * FROM image_metadata", conn)
    mo.md(f"Loaded **{len(df_meta)}** images from `image_metadata`.")
    return (df_meta,)


@app.cell
def __(df_meta, mo, pd):
    # Exclusion Counts
    total = len(df_meta)
    hand_flagged = df_meta["is_hand_flagged_bad"].sum()
    not_saturn = (df_meta["is_saturn_target"] == 0).sum()
    used = df_meta["is_used"].sum()

    summary_data = {
        "Metric": [
            "Total Ingested",
            "Hand Flagged Bad",
            "Not Saturn Target",
            "Used (Saturn Target & Not Bad)",
        ],
        "Count": [total, hand_flagged, not_saturn, used],
    }
    summary_table = mo.ui.table(pd.DataFrame(summary_data))
    mo.md(f"### QC Summary Table\n{summary_table}")
    return hand_flagged, not_saturn, summary_data, summary_table, total, used


@app.cell
def __(df_meta, mo, pd, plt):
    # Stacked timeline of used vs excluded per day
    df_meta["date"] = pd.to_datetime(df_meta["image_time"]).dt.date
    df_grouped = df_meta.groupby(["date", "is_used"]).size().unstack(fill_value=0)

    # Ensure both columns exist
    if 0 not in df_grouped.columns:
        df_grouped[0] = 0
    if 1 not in df_grouped.columns:
        df_grouped[1] = 0

    df_grouped = df_grouped.rename(columns={0: "Excluded", 1: "Used"})

    fig, ax = plt.subplots(figsize=(10, 4))
    df_grouped.plot(kind="bar", stacked=True, ax=ax, color=["#ef5350", "#66bb6a"])
    ax.set_title("QC Status Stacked Timeline Per Day")
    ax.set_ylabel("Image Count")
    ax.set_xlabel("Date")
    plt.xticks(rotation=45)
    plt.tight_layout()
    qc_timeline = mo.as_html(fig)
    plt.close()
    qc_timeline
    return df_grouped, qc_timeline


@app.cell
def __(base64, config, df_meta, io, mo, np, os, pickle, Image):
    def img_to_html_qc(product_id, reason, width=120):
        pkl_path = os.path.join(config.IMAGES_DIR, f"{product_id}.pkl")
        if not os.path.exists(pkl_path):
            return f"<div style='width:{width}px;height:{width}px;background:#eee;display:flex;flex-direction:column;align-items:center;justify-content:center;color:#666;font-size:10px;'>Missing<br/>{product_id}</div>"

        with open(pkl_path, "rb") as f:
            img = pickle.load(f)

        # Basic 1%-99% normalize for display
        p01, p99 = np.percentile(img, [1.0, 99.0])
        denom = p99 - p01
        norm = np.clip((img - p01) / denom, 0.0, 1.0) if denom != 0 else np.zeros_like(img)
        uint_img = (norm * 255.0).astype(np.uint8)

        pil_img = Image.fromarray(uint_img, mode="L").resize((width, width))
        buf = io.BytesIO()
        pil_img.save(buf, format="PNG")
        b64_str = base64.b64encode(buf.getvalue()).decode("utf-8")
        return f"<div style='text-align:center;font-size:10px;font-family:monospace;margin-bottom:15px;'><img src='data:image/png;base64,{b64_str}' style='border:1px solid #ffcdd2;border-radius:4px;' /><br/><b>{product_id}</b><br/><span style='color:#c62828;'>{reason}</span></div>"

    return (img_to_html_qc,)


@app.cell
def __(df_meta, img_to_html_qc, mo):
    mo.md("### Sample of Excluded Images and Exclusion Reason")
    # Filter excluded
    df_ex = df_meta[df_meta["is_used"] == 0]

    ex_list = []
    for _, r in df_ex.iterrows():
        reasons = []
        if r["is_hand_flagged_bad"] == 1:
            reasons.append("Flagged Bad")
        if r["is_saturn_target"] == 0:
            reasons.append(f"Target: {r['target_name']}")
        reason_str = ", ".join(reasons)
        ex_list.append((r["product_id"], reason_str))

    # Pick a sample of 16 excluded products
    import random

    random.seed(42)
    sample_ex = random.sample(ex_list, min(16, len(ex_list))) if ex_list else []

    grid_ex_html = "".join(img_to_html_qc(pid, reason) for pid, reason in sample_ex)
    mo.Html(
        f"<div style='display:grid;grid-template-columns:repeat(auto-fill, minmax(130px, 1fr));gap:10px;'>{grid_ex_html}</div>"
    )
    return df_ex, ex_list, grid_ex_html, sample_ex


if __name__ == "__main__":
    app.run()
