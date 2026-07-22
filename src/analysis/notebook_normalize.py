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
    mo.md("# Normalization Diagnostics")
    conn = sqlite3.connect(config.DB_PATH)
    return (conn,)


@app.cell
def __(conn, mo, pd):
    df_norm = pd.read_sql_query(
        """
        SELECT n.product_id, n.p01, n.p99, m.image_time
        FROM histogram_norm n
        JOIN image_metadata m ON n.product_id = m.product_id
        """,
        conn,
    )
    mo.md(f"Loaded **{len(df_norm)}** rows from `histogram_norm` table joined with metadata.")
    return (df_norm,)


@app.cell
def __(df_norm, mo, pd, plt):
    if not df_norm.empty:
        df_norm["time_dt"] = pd.to_datetime(df_norm["image_time"])
        df_norm["diff"] = df_norm["p99"] - df_norm["p01"]

        # Scatter: p99 vs image_time
        fig, ax = plt.subplots(figsize=(8, 3.5))
        ax.scatter(
            df_norm["time_dt"], df_norm["p99"], color="#ef5350", alpha=0.6, edgecolors="none"
        )
        ax.set_title("99th Percentile (p99) vs Image Time")
        ax.set_ylabel("p99 Intensity")
        ax.set_xlabel("Time")
        plt.tight_layout()
        p99_scatter = mo.as_html(fig)
        plt.close()

        # Scatter: p99 - p01 vs image_time
        fig, ax = plt.subplots(figsize=(8, 3.5))
        ax.scatter(
            df_norm["time_dt"], df_norm["diff"], color="#00acc1", alpha=0.6, edgecolors="none"
        )
        ax.set_title("Percentile Range (p99 - p01) vs Image Time")
        ax.set_ylabel("Range (p99 - p01)")
        ax.set_xlabel("Time")
        plt.tight_layout()
        diff_scatter = mo.as_html(fig)
        plt.close()
    else:
        p99_scatter = "No data."
        diff_scatter = "No data."

    return diff_scatter, p99_scatter


@app.cell
def __(diff_scatter, mo, p99_scatter):
    mo.vstack([p99_scatter, diff_scatter])
    return


@app.cell
def __(base64, config, io, mo, np, os, pickle, Image):
    def img_to_html_side_by_side(product_id, p01, p99, width=150):
        pkl_path = os.path.join(config.IMAGES_DIR, f"{product_id}.pkl")
        if not os.path.exists(pkl_path):
            return f"<div>Missing product: {product_id}</div>"

        with open(pkl_path, "rb") as f:
            img = pickle.load(f)

        # 1. Raw image thumbnail (scaled linearly 0-255 using min/max of raw image)
        raw_min = img.min()
        raw_max = img.max()
        raw_denom = raw_max - raw_min
        raw_norm = (
            np.clip((img - raw_min) / raw_denom, 0.0, 1.0) if raw_denom != 0 else np.zeros_like(img)
        )
        raw_uint = (raw_norm * 255.0).astype(np.uint8)
        raw_pil = Image.fromarray(raw_uint, mode="L").resize((width, width))

        buf_raw = io.BytesIO()
        raw_pil.save(buf_raw, format="PNG")
        raw_b64 = base64.b64encode(buf_raw.getvalue()).decode("utf-8")

        # 2. Rescaled image thumbnail (using local p01 / p99)
        denom = p99 - p01
        rescale_norm = np.clip((img - p01) / denom, 0.0, 1.0) if denom != 0 else np.zeros_like(img)
        rescale_uint = (rescale_norm * 255.0).astype(np.uint8)
        rescale_pil = Image.fromarray(rescale_uint, mode="L").resize((width, width))

        buf_rescale = io.BytesIO()
        rescale_pil.save(buf_rescale, format="PNG")
        rescale_b64 = base64.b64encode(buf_rescale.getvalue()).decode("utf-8")

        # HTML block layout
        return f"""
        <div style="border: 1px solid #ddd; padding: 10px; border-radius: 6px; text-align: center; font-family: monospace; font-size: 11px;">
            <h4>{product_id}</h4>
            <p>p01: {p01:.2f} | p99: {p99:.2f}</p>
            <div style="display: flex; gap: 10px; justify-content: center;">
                <div>
                    <img src="data:image/png;base64,{raw_b64}" />
                    <br/>Raw Scaled
                </div>
                <div>
                    <img src="data:image/png;base64,{rescale_b64}" />
                    <br/>Rescaled (p01-p99)
                </div>
            </div>
        </div>
        """

    return img_to_html_side_by_side


@app.cell
def __(df_norm, img_to_html_side_by_side, mo):
    mo.md("### Side-by-Side Comparison: Raw vs Rescaled")

    # Take a small sample of 3 products to compare
    comparison_html = ""
    if not df_norm.empty:
        # Sample 3 items across the set
        sample_rows = df_norm.sample(min(3, len(df_norm)), random_state=42)
        for _, r in sample_rows.iterrows():
            comparison_html += img_to_html_side_by_side(r["product_id"], r["p01"], r["p99"])

    mo.Html(f"<div style='display: flex; gap: 15px; flex-wrap: wrap;'>{comparison_html}</div>")
    return comparison_html, sample_rows


if __name__ == "__main__":
    app.run()
