import marimo

__generated_with = "0.23.8"
app = marimo.App(width="full")


@app.cell
def _():
    import sqlite3
    import pandas as pd
    import numpy as np
    import matplotlib.pyplot as plt
    import seaborn as sns
    import marimo as mo
    from pathlib import Path
    from datetime import datetime
    import pickle
    from PIL import Image, ImageDraw
    import io
    
    # Import rendering math directly from our module
    from voyager_flyby.synthesis import render_saturn_model

    return (
        Image,
        ImageDraw,
        Path,
        datetime,
        io,
        mo,
        np,
        pd,
        pickle,
        plt,
        sns,
        sqlite3,
        render_saturn_model,
    )


@app.cell
def _(Path, datetime, pd, sqlite3):
    try:
        _root = Path(__file__).resolve().parent.parent.parent
    except NameError:
        _root = Path.cwd().parent.parent if Path.cwd().name == "analysis" else Path.cwd()

    db_path = _root / "data/cache/voyager_cache.sqlite"
    if not db_path.exists():
        df = pd.DataFrame()
        db_error = f"Database not found at {db_path}. Please run database initialization, ingestion, and synthesis stages first."
    else:
        db_error = None
        conn = sqlite3.connect(str(db_path))
        query = """
            SELECT 
                m.img_member,
                m.start_time,
                m.exposure_duration,
                m.filter_name,
                m.instrument_name,
                m.image_lines,
                m.image_line_samples,
                m.pickle_path,
                a.saturn_center_x,
                a.saturn_center_y,
                a.saturn_radius,
                a.spring_center_x,
                a.spring_center_y,
                a.cog_x,
                a.cog_y,
                a.synth_center_x,
                a.synth_center_y,
                a.synth_radius,
                a.synth_ring_inclination,
                a.synth_ring_roll,
                a.synth_illum_azimuth,
                a.synth_illum_phase,
                a.synth_trunc_left,
                a.synth_trunc_right,
                a.synth_trunc_top,
                a.synth_trunc_bottom,
                a.flagged_bad
            FROM image_metadata m
            LEFT JOIN image_analysis a USING (img_member)
            WHERE m.is_target = 1
              AND (
                (m.start_time >= '1980-10-20' AND m.start_time < '1980-12-01' AND m.instrument_name LIKE '%WIDE ANGLE%')
                OR
                ((m.start_time < '1980-10-20' OR m.start_time >= '1980-12-01') AND m.instrument_name NOT LIKE '%WIDE ANGLE%')
              )
        """
        df = pd.read_sql_query(query, conn)
        conn.close()

        df['exposure_duration'] = pd.to_numeric(df['exposure_duration'], errors='coerce')
        df['saturn_radius'] = pd.to_numeric(df['saturn_radius'], errors='coerce')
        df['synth_radius'] = pd.to_numeric(df['synth_radius'], errors='coerce')
        
        # Numeric conversions for synthesis params
        for col in [
            'synth_center_x', 'synth_center_y', 'synth_ring_inclination',
            'synth_ring_roll', 'synth_illum_azimuth', 'synth_illum_phase',
            'synth_trunc_left', 'synth_trunc_right', 'synth_trunc_top', 'synth_trunc_bottom'
        ]:
            df[col] = pd.to_numeric(df[col], errors='coerce')

        df['flagged_bad'] = df['flagged_bad'].fillna(0).astype(int)

        def parse_date(d_str):
            if not isinstance(d_str, str):
                return pd.NaT
            if d_str.endswith('Z'):
                d_str = d_str[:-1] + '+00:00'
            try:
                return datetime.fromisoformat(d_str)
            except:
                return pd.NaT
        df['date'] = df['start_time'].apply(parse_date)
        df = df.sort_values('date').reset_index(drop=True)
        df['frame_index'] = df.index
        
    return db_error, df


@app.cell
def _(db_error, mo):
    if db_error:
        header = mo.md(f"### ❌ Error\n{db_error}")
        show_only_completed = None
    else:
        header = mo.md("# 🪐 Voyager Saturn Flyby: Analysis by Synthesis Diagnostics")
        show_only_completed = mo.ui.checkbox(value=True, label="Show only completed synthesis fits")
    return header, show_only_completed


@app.cell
def _(df, show_only_completed):
    if df.empty:
        filtered_df = df
    elif show_only_completed is not None and show_only_completed.value:
        # Filter for frames where synthesis center is populated and valid
        filtered_df = df[df['synth_center_x'].notna() & (df['synth_center_x'] > 0)].reset_index(drop=True)
    else:
        filtered_df = df
    return (filtered_df,)


@app.cell
def _(df, filtered_df, mo):
    if df.empty:
        stat_cards = mo.md("No data loaded.")
    else:
        total_frames = len(df)
        synth_fits_count = df['synth_center_x'].notna().sum()
        showing_count = len(filtered_df)
        
        stat_cards = mo.hstack([
            mo.stat(value=str(total_frames), label="Total Active Flyby Frames"),
            mo.stat(value=str(synth_fits_count), label="Completed Fits (Stored)"),
            mo.stat(value=str(showing_count), label="Showing Frames"),
        ], justify="start")
    return (stat_cards,)


@app.cell
def _(mo):
    get_index, set_index = mo.state(0)
    return get_index, set_index


@app.cell
def _(filtered_df, get_index, mo, set_index):
    if filtered_df.empty:
        frame_slider = None
        slider_view = mo.md("")
    else:
        max_idx = len(filtered_df) - 1
        _curr_idx = get_index()
        if _curr_idx > max_idx:
            _curr_idx = max_idx

        frame_slider = mo.ui.slider(
            start=0,
            stop=max_idx,
            step=1,
            value=_curr_idx,
            on_change=set_index,
            label="Select Frame Index"
        )

        btn_prev_10 = mo.ui.button(
            label="⏪ -10",
            on_click=lambda _: set_index(max(0, get_index() - 10))
        )
        btn_prev_1 = mo.ui.button(
            label="◀ -1",
            on_click=lambda _: set_index(max(0, get_index() - 1))
        )
        btn_next_1 = mo.ui.button(
            label="+1 ▶",
            on_click=lambda _: set_index(min(max_idx, get_index() + 1))
        )
        btn_next_10 = mo.ui.button(
            label="+10 ⏩",
            on_click=lambda _: set_index(min(max_idx, get_index() + 10))
        )

        slider_view = mo.hstack([
            btn_prev_10,
            btn_prev_1,
            frame_slider,
            btn_next_1,
            btn_next_10
        ], justify="center", align="center", gap=2)

    slider_view
    return (frame_slider,)


@app.cell
def _(filtered_df, frame_slider, mo):
    if filtered_df.empty or frame_slider is None:
        info_panel = mo.md("No frame selected.")
    else:
        _row = filtered_df.iloc[frame_slider.value]
        info_panel = mo.md(
            f"### Frame Details\n"
            f"**Flyby Index**: {_row['frame_index']} | "
            f"**File**: `{_row['img_member'].split('/')[-1]}`\n\n"
            f"**Time**: `{_row['start_time']}` | "
            f"**Filter**: `{_row['filter_name']}` | "
            f"**Exposure**: `{_row['exposure_duration']}s`"
        )
    return (info_panel,)


@app.cell
def _(Image, ImageDraw, filtered_df, frame_slider, io, mo, np, pickle, render_saturn_model):
    if filtered_df.empty or frame_slider is None:
        render_output = mo.md("No active data to display.")
    else:
        _row = filtered_df.iloc[frame_slider.value]
        pkl_path = _row['pickle_path']
        
        import os
        if not pkl_path or not os.path.exists(pkl_path):
            render_output = mo.md(f"⚠️ Image pickle not found at `{pkl_path}`. Make sure to ingest raw tapes first.")
        else:
            with open(pkl_path, "rb") as f:
                arr = pickle.load(f)
                
            # Normalize for viewing
            p1, p99 = np.percentile(arr, (1, 99))
            if p99 > p1:
                arr_norm = np.clip(arr, p1, p99)
                arr_norm = (arr_norm - p1) / (p99 - p1) * 255.0
            else:
                arr_norm = arr.copy()
            
            h, w = arr.shape
            img_raw = Image.fromarray(arr_norm.astype(np.uint8)).convert("RGB")
            
            # Setup parameter rendering inputs
            cx = _row['synth_center_x']
            cy = _row['synth_center_y']
            rad = _row['synth_radius']
            ring_inc = _row['synth_ring_inclination']
            ring_roll = _row['synth_ring_roll']
            illum_az = _row['synth_illum_azimuth']
            illum_ph = _row['synth_illum_phase']
            tl = _row['synth_trunc_left']
            tr = _row['synth_trunc_right']
            tt = _row['synth_trunc_top']
            tb = _row['synth_trunc_bottom']
            
            has_fit = (cx is not None and cy is not None and rad is not None and not np.isnan(cx))
            
            if not has_fit:
                render_output = mo.md("⚠️ No synthesis fit results computed for this frame.")
            else:
                # Render synthesized image
                params = [cx, cy, rad, ring_inc, ring_roll, illum_az, illum_ph, tl, tr, tt, tb]
                synth_arr = render_saturn_model(params, w, h)
                img_synth = Image.fromarray((np.clip(synth_arr, 0.0, 1.0) * 255.0).astype(np.uint8)).convert("RGB")
                
                # Render overlay on raw image
                img_overlay = img_raw.copy()
                draw = ImageDraw.Draw(img_overlay)
                
                # Saturn body (green outline)
                draw.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], outline=(0, 255, 0), width=2)
                
                # Inner & outer rings (cyan outlines)
                r_in = 1.11 * rad
                r_out = 2.27 * rad
                
                def get_ring_pts(r_val):
                    pts = []
                    for theta in np.linspace(0, 2 * np.pi, 100):
                        px = r_val * (np.cos(theta) * (-np.sin(ring_roll)) - np.sin(theta) * np.cos(ring_inc) * np.cos(ring_roll))
                        py = r_val * (np.cos(theta) * np.cos(ring_roll) - np.sin(theta) * np.cos(ring_inc) * np.sin(ring_roll))
                        pts.append((cx + px, cy + py))
                    return pts
                
                draw.polygon(get_ring_pts(r_out), outline=(0, 255, 255))
                draw.polygon(get_ring_pts(r_in), outline=(0, 255, 255))
                
                # Truncation boundary (red box)
                draw.rectangle([tl, tt, tr, tb], outline=(255, 0, 0), width=2)
                
                # Convert Pillow images to bytes for displaying in Marimo
                def img_to_bytes(im):
                    buf = io.BytesIO()
                    im.save(buf, format="JPEG")
                    return buf.getvalue()
                
                raw_bytes = img_to_bytes(img_raw)
                overlay_bytes = img_to_bytes(img_overlay)
                synth_bytes = img_to_bytes(img_synth)
                
                # Parameters table
                params_md = mo.md(
                    f"#### Fit Parameters\n"
                    f"* **Center**: `({cx:.2f}, {cy:.2f})`\n"
                    f"* **Radius ($R$)**: `{rad:.2f} px`\n"
                    f"* **Ring Inclination ($i$)**: `{np.degrees(ring_inc):.2f}°`\n"
                    f"* **Ring Roll ($\\alpha$)**: `{np.degrees(ring_roll):.2f}°`\n"
                    f"* **Sun Azimuth ($\\phi$)**: `{np.degrees(illum_az):.2f}°`\n"
                    f"* **Sun Phase ($\\theta$)**: `{np.degrees(illum_ph):.2f}°`\n"
                    f"* **Truncation Box**: `L:{tl:.0f}, R:{tr:.0f}, T:{tt:.0f}, B:{tb:.0f}`"
                )
                
                render_output = mo.vstack([
                    mo.hstack([
                        mo.vstack([mo.md("#### Raw Image"), mo.image(raw_bytes)]),
                        mo.vstack([mo.md("#### Fitted Overlays"), mo.image(overlay_bytes)]),
                        mo.vstack([mo.md("#### Synthesized Model"), mo.image(synth_bytes)])
                    ], justify="space-around"),
                    mo.md("<br>"),
                    params_md
                ])
                
    return (render_output,)


@app.cell
def _(filtered_df, io, mo, np, plt):
    if filtered_df.empty or 'synth_center_x' not in filtered_df.columns or filtered_df['synth_center_x'].isna().all():
        plots_output = mo.md("No synthesis fit curves computed to plot trends.")
    else:
        fig, axes = plt.subplots(3, 2, figsize=(14, 12))
        
        valid_df = filtered_df[filtered_df['synth_center_x'].notna()].copy()
        indices = valid_df['frame_index']
        
        # 1. Radius
        axes[0, 0].plot(indices, valid_df['synth_radius'], label="Synthesis Radius", color="green", marker="o", markersize=3)
        axes[0, 0].plot(indices, valid_df['saturn_radius'], label="Hough Radius", color="gray", alpha=0.5, linestyle="--")
        axes[0, 0].set_title("Saturn Radius (px)")
        axes[0, 0].legend()
        axes[0, 0].grid(True)
        
        # 2. Ring Inclination
        axes[0, 1].plot(indices, np.degrees(valid_df['synth_ring_inclination']), color="blue", marker="s", markersize=3)
        axes[0, 1].set_title("Ring Inclination (deg)")
        axes[0, 1].grid(True)
        
        # 3. Ring Roll
        axes[1, 0].plot(indices, np.degrees(valid_df['synth_ring_roll']), color="purple", marker="^", markersize=3)
        axes[1, 0].set_title("Ring Roll (deg)")
        axes[1, 0].grid(True)
        
        # 4. Sun Phase Angle
        axes[1, 1].plot(indices, np.degrees(valid_df['synth_illum_phase']), color="orange", marker="d", markersize=3)
        axes[1, 1].set_title("Solar Phase Angle (deg)")
        axes[1, 1].grid(True)
        
        # 5. Sun Azimuth
        axes[2, 0].plot(indices, np.degrees(valid_df['synth_illum_azimuth']), color="red", marker="x", markersize=3)
        axes[2, 0].set_title("Solar Azimuth Angle (deg)")
        axes[2, 0].grid(True)
        
        # 6. Center Offset Differences
        diff_x = valid_df['synth_center_x'] - valid_df['spring_center_x'].fillna(valid_df['cog_x'])
        diff_y = valid_df['synth_center_y'] - valid_df['spring_center_y'].fillna(valid_df['cog_y'])
        axes[2, 1].plot(indices, diff_x, label="DX (Synth - Spring)", color="indigo", alpha=0.8)
        axes[2, 1].plot(indices, diff_y, label="DY (Synth - Spring)", color="teal", alpha=0.8)
        axes[2, 1].set_title("Center Position Correction (px)")
        axes[2, 1].legend()
        axes[2, 1].grid(True)
        
        plt.tight_layout()
        
        buf = io.BytesIO()
        plt.savefig(buf, format="png", dpi=120)
        buf.seek(0)
        plt.close()
        
        plots_output = mo.vstack([
            mo.md("### 📈 Parameter Temporal Evolution Curves"),
            mo.image(buf.getvalue())
        ])
        
    return (plots_output,)


@app.cell
def _(header, show_only_completed, info_panel, mo, plots_output, render_output, stat_cards):
    body = mo.vstack([
        header,
        show_only_completed,
        stat_cards,
        mo.md("<hr>"),
        info_panel,
        render_output,
        mo.md("<br><hr>"),
        plots_output
    ])
    return (body,)


@app.cell
def _(body):
    body
    return


if __name__ == "__main__":
    app.run()
