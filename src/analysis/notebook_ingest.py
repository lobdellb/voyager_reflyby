import marimo

__generated_with = "0.1.0"
app = marimo.App(width="medium")


@app.cell
def __():
    import base64
    import io
    import os
    import pickle
    import random
    import sqlite3

    import marimo as mo
    import matplotlib.pyplot as plt
    import numpy as np
    import pandas as pd
    from PIL import Image

    import voyager_flyby.config as config

    return base64, config, io, marimo, mo, np, os, pd, pickle, plt, random, sqlite3, Image


@app.cell
def __(config, mo, sqlite3):
    mo.md("# Ingest Diagnostics")
    conn = sqlite3.connect(config.DB_PATH)
    return (conn,)


@app.cell
def __(conn, mo, pd):
    df_meta = pd.read_sql_query("SELECT * FROM image_metadata", conn)
    mo.md(f"Loaded **{len(df_meta)}** images from `image_metadata` table.")
    return (df_meta,)


@app.cell
def __(df_meta, mo, plt):
    # Bar chart: image count by target_name
    fig, ax = plt.subplots(figsize=(6, 3))
    df_meta["target_name"].value_counts().plot(kind="bar", ax=ax, color="#64b5f6")
    ax.set_title("Image Count by Target Name")
    ax.set_ylabel("Count")
    plt.tight_layout()
    target_chart = mo.as_html(fig)
    plt.close()

    # Bar chart: image count by filter_name
    fig, ax = plt.subplots(figsize=(8, 3))
    df_meta["filter_name"].value_counts().plot(kind="bar", ax=ax, color="#81c784")
    ax.set_title("Image Count by Filter Name")
    ax.set_ylabel("Count")
    plt.tight_layout()
    filter_chart = mo.as_html(fig)
    plt.close()

    # Bar chart: image count by instrument_name
    fig, ax = plt.subplots(figsize=(6, 3))
    df_meta["instrument_name"].value_counts().plot(kind="bar", ax=ax, color="#ffb74d")
    ax.set_title("Image Count by Instrument")
    ax.set_ylabel("Count")
    plt.tight_layout()
    instrument_chart = mo.as_html(fig)
    plt.close()

    return filter_chart, instrument_chart, target_chart


@app.cell
def __(filter_chart, instrument_chart, mo, target_chart):
    mo.hstack([target_chart, instrument_chart])
    return


@app.cell
def __(filter_chart):
    filter_chart
    return


@app.cell
def __(df_meta, mo, pd, plt):
    # Parse image_time and plot per-day timeline
    df_meta["date"] = pd.to_datetime(df_meta["image_time"]).dt.date
    fig, ax = plt.subplots(figsize=(10, 4))
    df_meta.groupby("date").size().plot(kind="area", ax=ax, color="#ba68c8", alpha=0.5)
    df_meta.groupby("date").size().plot(kind="line", ax=ax, color="#ba68c8")
    ax.set_title("Ingested Images Per Day Timeline")
    ax.set_ylabel("Image Count")
    ax.set_xlabel("Date")
    plt.tight_layout()
    timeline_chart = mo.as_html(fig)
    plt.close()
    timeline_chart
    return (timeline_chart,)


@app.cell
def __(base64, config, df_meta, io, mo, np, os, pickle, Image):
    def img_to_html(product_id, width=120):
        pkl_path = os.path.join(config.IMAGES_DIR, f"{product_id}.pkl")
        if not os.path.exists(pkl_path):
            return f"<div style='width:{width}px;height:{width}px;background:#eee;display:flex;align-items:center;justify-content:center;color:#666;'>Missing</div>"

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
        return f"<div style='text-align:center;font-size:10px;font-family:monospace;'><img src='data:image/png;base64,{b64_str}' style='border:1px solid #ccc;border-radius:4px;' /><br/>{product_id}</div>"

    return (img_to_html,)


@app.cell
def __(df_meta, img_to_html, mo):
    # Random Sample
    mo.md("### Random Sample of 16 Ingested Images")
    pids = df_meta["product_id"].tolist()
    sample_pids = (
        sorted(pids)[:16] if len(pids) <= 16 else sorted(pids)[:16]
    )  # placeholder logic for selection
    # Let's pick 16 random items
    import random

    random.seed(42)
    sample_pids = random.sample(pids, min(16, len(pids))) if pids else []

    grid_html = "".join(img_to_html(pid) for pid in sample_pids)
    mo.Html(
        f"<div style='display:grid;grid-template-columns:repeat(auto-fill, minmax(130px, 1fr));gap:10px;'>{grid_html}</div>"
    )
    return grid_html, sample_pids


@app.cell
def __(df_meta, img_to_html, mo, pd):
    # Close-approach sample (sorted closest by date, e.g. mid flyby around Nov 12-14)
    mo.md("### Close-Approach Images Sample")
    # Closest approach image selection based on middle time
    df_meta["dt"] = pd.to_datetime(df_meta["image_time"])
    middle_time = pd.Timestamp("1980-11-12 12:00:00", tz="UTC")
    df_closest = df_meta.iloc[(df_meta["dt"] - middle_time).abs().argsort()[:16]]

    closest_pids = df_closest["product_id"].tolist()
    closest_grid_html = "".join(img_to_html(pid) for pid in closest_pids)
    mo.Html(
        f"<div style='display:grid;grid-template-columns:repeat(auto-fill, minmax(130px, 1fr));gap:10px;'>{closest_grid_html}</div>"
    )
    return closest_grid_html, closest_pids, df_closest, middle_time


if __name__ == "__main__":
    app.run()
