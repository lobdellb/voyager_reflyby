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
    from PIL import Image, ImageDraw

    import voyager_flyby.config as config

    return base64, config, io, marimo, mo, np, os, pd, pickle, plt, sqlite3, Image, ImageDraw


@app.cell
def __(config, mo, sqlite3):
    mo.md("# Center of Gravity (CoG) Diagnostics")
    conn = sqlite3.connect(config.DB_PATH)
    return (conn,)


@app.cell
def __(conn, mo, pd):
    df_cog = pd.read_sql_query(
        """
        SELECT c.*, m.image_time, n.p01, n.p99
        FROM image_cog c
        JOIN image_metadata m ON c.product_id = m.product_id
        LEFT JOIN histogram_norm n ON c.product_id = n.product_id
        """,
        conn,
    )
    mo.md(f"Loaded **{len(df_cog)}** rows from `image_cog` joined with metadata/norm.")
    return (df_cog,)


@app.cell
def __(df_cog, mo, np, pd, plt):
    if not df_cog.empty:
        df_cog["time_dt"] = pd.to_datetime(df_cog["image_time"])
        # Map time to float for coloring
        times_float = df_cog["time_dt"].astype(np.int64)

        # Scatter: cog_row vs cog_col
        fig, ax = plt.subplots(figsize=(6, 5.5))
        sc = ax.scatter(
            df_cog["cog_col"],
            df_cog["cog_row"],
            c=times_float,
            cmap="viridis",
            alpha=0.8,
            edgecolors="none",
        )
        ax.set_title("CoG Centroid Location (col=X, row=Y)")
        ax.set_xlabel("Centroid Column (cog_col)")
        ax.set_ylabel("Centroid Row (cog_row)")
        ax.invert_yaxis()  # Image coordinates: row=0 at top
        ax.grid(True, linestyle="--", alpha=0.5)
        # Add colorbar labeled with date limits
        cbar = fig.colorbar(sc, ax=ax)
        cbar.set_ticks([])  # simplify

        plt.tight_layout()
        cog_scatter = mo.as_html(fig)
        plt.close()
    else:
        cog_scatter = "No data."

    cog_scatter
    return cbar, cog_scatter, sc, times_float


@app.cell
def __(df_cog, mo, plt):
    if not df_cog.empty:
        # Timelines of cog_row and cog_col
        fig, axes = plt.subplots(2, 1, figsize=(10, 5), sharex=True)

        # Column
        axes[0].plot(
            df_cog["time_dt"],
            df_cog["cog_col"],
            color="#3f51b5",
            marker="o",
            linestyle="none",
            alpha=0.7,
        )
        axes[0].set_title("Centroid Column Location vs Time")
        axes[0].set_ylabel("cog_col")
        axes[0].grid(True)

        # Row
        axes[1].plot(
            df_cog["time_dt"],
            df_cog["cog_row"],
            color="#e91e63",
            marker="o",
            linestyle="none",
            alpha=0.7,
        )
        axes[1].set_title("Centroid Row Location vs Time")
        axes[1].set_ylabel("cog_row")
        axes[1].grid(True)

        plt.tight_layout()
        cog_timelines = mo.as_html(fig)
        plt.close()
    else:
        cog_timelines = "No data."

    cog_timelines
    return axes, cog_timelines, fig


@app.cell
def __(df_cog, mo, plt):
    if not df_cog.empty:
        # Timelines of spread and edge distance
        fig, axes = plt.subplots(2, 1, figsize=(10, 5), sharex=True)

        # Spread
        axes[0].plot(
            df_cog["time_dt"],
            df_cog["cog_spread_px"],
            color="#009688",
            marker="o",
            linestyle="none",
            alpha=0.7,
        )
        axes[0].set_title("Weighted RMS Spread vs Time")
        axes[0].set_ylabel("Spread (px)")
        axes[0].grid(True)

        # Edge Distance
        axes[1].plot(
            df_cog["time_dt"],
            df_cog["cog_edge_dist_px"],
            color="#ff9800",
            marker="o",
            linestyle="none",
            alpha=0.7,
        )
        axes[1].set_title("Edge Distance vs Time")
        axes[1].set_ylabel("Edge Distance (px)")
        axes[1].grid(True)

        plt.tight_layout()
        diag_timelines = mo.as_html(fig)
        plt.close()
    else:
        diag_timelines = "No data."

    diag_timelines
    return diag_timelines, axes, fig


@app.cell
def __(base64, config, io, mo, np, os, pickle, Image, ImageDraw):
    def img_to_html_cog(product_id, r_c, c_c, p01, p99, width=120):
        pkl_path = os.path.join(config.IMAGES_DIR, f"{product_id}.pkl")
        if not os.path.exists(pkl_path):
            return f"<div>Missing: {product_id}</div>"

        with open(pkl_path, "rb") as f:
            img = pickle.load(f)

        # Rescale
        denom = p99 - p01 if p99 and p01 else img.max() - img.min()
        p_min = p01 if p01 else img.min()

        norm = np.clip((img - p_min) / denom, 0.0, 1.0) if denom != 0 else np.zeros_like(img)
        uint_img = (norm * 255.0).astype(np.uint8)

        # Resize to thumbnail width
        pil_img = Image.fromarray(uint_img, mode="L").resize((width, width))

        # Overlay the centroid dot (scale coordinates to resized width)
        # Original coordinates are in 1000x1000 frame
        scale_fac = width / 1000.0
        r_resized = r_c * scale_fac if r_c is not None else None
        c_resized = c_c * scale_fac if c_c is not None else None

        if r_resized is not None and c_resized is not None:
            draw = ImageDraw.Draw(pil_img)
            # Draw a small red circle
            rad = 3
            draw.ellipse(
                [(c_resized - rad, r_resized - rad), (c_resized + rad, r_resized + rad)],
                fill="red",
                outline="red",
            )

        buf = io.BytesIO()
        pil_img.save(buf, format="PNG")
        b64_str = base64.b64encode(buf.getvalue()).decode("utf-8")

        return f"""
        <div style='text-align:center; font-family:monospace; font-size:10px;'>
            <img src='data:image/png;base64,{b64_str}' style='border:1px solid #ccc; border-radius:4px;' />
            <br/>{product_id}
            <br/>({int(r_c or 0)}, {int(c_c or 0)})
        </div>
        """

    return img_to_html_cog


@app.cell
def __(df_cog, img_to_html_cog, mo):
    mo.md("### Sample of Frames with CoG Centroid Overlay (Red Dot)")

    overlay_html = ""
    if not df_cog.empty:
        # Sample N frames across the dataset
        sample_rows = df_cog.dropna(subset=["cog_row", "cog_col"]).sample(
            min(8, len(df_cog)), random_state=123
        )
        for _, r in sample_rows.iterrows():
            overlay_html += img_to_html_cog(
                r["product_id"], r["cog_row"], r["cog_col"], r["p01"], r["p99"]
            )

    mo.Html(
        f"<div style='display: grid; grid-template-columns: repeat(auto-fill, minmax(130px, 1fr)); gap: 15px;'>{overlay_html}</div>"
    )
    return overlay_html, sample_rows


if __name__ == "__main__":
    app.run()
