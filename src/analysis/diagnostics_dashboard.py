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
        df_reg = pd.DataFrame()
        db_error = f"Database not found at {db_path}. Please run database initialization and ingestion first."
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
                a.cog_x,
                a.cog_y,
                a.cog_std,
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
        df['cog_std'] = pd.to_numeric(df['cog_std'], errors='coerce')
        df['saturn_center_x'] = pd.to_numeric(df['saturn_center_x'], errors='coerce')
        df['saturn_center_y'] = pd.to_numeric(df['saturn_center_y'], errors='coerce')
        df['cog_x'] = pd.to_numeric(df['cog_x'], errors='coerce')
        df['cog_y'] = pd.to_numeric(df['cog_y'], errors='coerce')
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

        # Query temporal_registration table
        conn = sqlite3.connect(str(db_path))
        reg_query = """
            SELECT 
                tr.frame_n_id,
                tr.frame_n_plus_1_id,
                tr.objective_name,
                tr.dx,
                tr.dy,
                tr.score,
                tr.second_best_score,
                tr.score_gap,
                tr.is_best_on_search_boundary,
                m_n.start_time AS start_time_n,
                m_n.pickle_path AS pickle_path_n,
                m_n_plus_1.pickle_path AS pickle_path_n_plus_1
            FROM temporal_registration tr
            LEFT JOIN image_metadata m_n ON tr.frame_n_id = m_n.img_member
            LEFT JOIN image_metadata m_n_plus_1 ON tr.frame_n_plus_1_id = m_n_plus_1.img_member
        """
        try:
            df_reg = pd.read_sql_query(reg_query, conn)
        except Exception:
            df_reg = pd.DataFrame()
        conn.close()

        if not df_reg.empty:
            df_reg['date'] = df_reg['start_time_n'].apply(parse_date)
            df_reg = df_reg.sort_values('date').reset_index(drop=True)
        else:
            df_reg = pd.DataFrame(columns=[
                'frame_n_id', 'frame_n_plus_1_id', 'objective_name', 
                'dx', 'dy', 'score', 'second_best_score', 'score_gap', 
                'is_best_on_search_boundary', 'start_time_n', 'date',
                'pickle_path_n', 'pickle_path_n_plus_1'
            ])
    return db_error, df, df_reg


@app.cell
def _(db_error, mo):
    if db_error:
        header = mo.md(f"### ❌ Error\n{db_error}")
    else:
        header = mo.md("# 📊 Voyager Flyby Diagnostics Dashboard")

    show_hough_failures = mo.ui.checkbox(label="Show only Hough failures (saturn_radius <= 0 or N/A)")
    show_cog_failures = mo.ui.checkbox(label="Show only COG failures (cog_x <= 0 or N/A)")
    return header, show_cog_failures, show_hough_failures


@app.cell
def _(df, mo):
    if df.empty:
        stat_cards = mo.md("No data loaded.")
    else:
        total_frames = len(df)
        flagged_bad_count = df['flagged_bad'].sum()
        hough_fail_count = len(df[(df['saturn_radius'] <= 0) | (df['saturn_radius'].isna())])
        cog_fail_count = len(df[(df['cog_x'] <= 0) | (df['cog_x'].isna())])

        stat_cards = mo.hstack([
            mo.stat(value=str(total_frames), label="Total Ingested (Filtered) Frames"),
            mo.stat(value=str(flagged_bad_count), label="Flagged Bad Frames"),
            mo.stat(value=str(hough_fail_count), label="Hough Failures"),
            mo.stat(value=str(cog_fail_count), label="COG Failures"),
        ], justify="start")
    return (stat_cards,)


@app.cell
def _(df, show_hough_failures):
    if df.empty:
        hough_filtered_df = df
    elif show_hough_failures.value:
        hough_filtered_df = df[(df['saturn_radius'] <= 0) | (df['saturn_radius'].isna())].reset_index(drop=True)
    else:
        hough_filtered_df = df
    return (hough_filtered_df,)


@app.cell
def _(hough_filtered_df, mo):
    if hough_filtered_df.empty:
        hough_slider = None
    else:
        hough_slider = mo.ui.slider(
            start=0,
            stop=len(hough_filtered_df) - 1,
            step=1,
            value=0,
            label="Select Hough Frame"
        )
    return (hough_slider,)


@app.cell
def _(
    Image,
    ImageDraw,
    Path,
    hough_filtered_df,
    hough_slider,
    io,
    mo,
    np,
    pd,
    pickle,
):
    if hough_filtered_df.empty or hough_slider is None:
        hough_inspect_view = mo.md("No frames to inspect.")
    else:
        h_row = hough_filtered_df.iloc[hough_slider.value]

        def h_fmt_float(val):
            if val is None or pd.isna(val):
                return "N/A"
            return f"{float(val):.1f}"

        # Metadata Table
        h_metadata_table = mo.md(f"""
        #### Frame: `{h_row['img_member'].split('/')[-1]}`

        | Parameter | Value |
        | --- | --- |
        | **Frame Index** | {h_row['frame_index']} |
        | **Date/Time** | {h_row['start_time']} |
        | **Instrument** | {h_row['instrument_name']} |
        | **Filter** | {h_row['filter_name']} |
        | **Exposure** | {h_fmt_float(h_row['exposure_duration'])} |
        | **Hough Center** | ({h_fmt_float(h_row['saturn_center_x'])}, {h_fmt_float(h_row['saturn_center_y'])}) |
        | **Hough Radius** | {h_fmt_float(h_row['saturn_radius'])} |
        | **Flagged Bad?** | {"🔴 Yes" if h_row['flagged_bad'] == 1 else "🟢 No"} |
        """)

        # Image Display
        h_img_view = mo.md("*No pickle data found at path.*")
        h_pkl_path = h_row.get('pickle_path')
        if isinstance(h_pkl_path, str) and h_pkl_path and Path(h_pkl_path).exists():
            try:
                with open(h_pkl_path, 'rb') as h_f:
                    h_arr = pickle.load(h_f)

                # Percentile Normalization
                h_p1, h_p99 = np.percentile(h_arr, (1, 99))
                if h_p99 > h_p1:
                    h_arr_adj = np.clip(h_arr, h_p1, h_p99)
                    h_arr_adj = (h_arr_adj - h_p1) / (h_p99 - h_p1) * 255.0
                else:
                    h_arr_adj = h_arr.copy()

                h_img_pil = Image.fromarray(h_arr_adj.astype(np.uint8)).convert("RGB")
                h_draw = ImageDraw.Draw(h_img_pil)

                # Draw Hough Center in Red
                h_hcx, h_hcy, h_hr = h_row['saturn_center_x'], h_row['saturn_center_y'], h_row['saturn_radius']
                if h_hcx is not None and not pd.isna(h_hcx) and h_hcx >= 0 and h_hcy is not None and not pd.isna(h_hcy) and h_hcy >= 0:
                    h_draw.ellipse([int(h_hcx-5), int(h_hcy-5), int(h_hcx+5), int(h_hcy+5)], fill="red")
                    if h_hr is not None and not pd.isna(h_hr) and h_hr > 0:
                        h_draw.ellipse([int(h_hcx-h_hr), int(h_hcy-h_hr), int(h_hcx+h_hr), int(h_hcy+h_hr)], outline="red", width=2)

                h_buf = io.BytesIO()
                h_img_pil.save(h_buf, format='PNG')
                h_img_view = mo.image(src=h_buf.getvalue(), width=450)
            except Exception as e:
                h_img_view = mo.md(f"Error loading image: {str(e)}")

        hough_inspect_view = mo.hstack([h_metadata_table, h_img_view], justify="space-around", align="center")
    return (hough_inspect_view,)


@app.cell
def _(df, show_cog_failures):
    if df.empty:
        cog_filtered_df = df
    elif show_cog_failures.value:
        cog_filtered_df = df[(df['cog_x'] <= 0) | (df['cog_x'].isna())].reset_index(drop=True)
    else:
        cog_filtered_df = df
    return (cog_filtered_df,)


@app.cell
def _(cog_filtered_df, mo):
    if cog_filtered_df.empty:
        cog_slider = None
    else:
        cog_slider = mo.ui.slider(
            start=0,
            stop=len(cog_filtered_df) - 1,
            step=1,
            value=0,
            label="Select COG Frame"
        )
    return (cog_slider,)


@app.cell
def _(
    Image,
    ImageDraw,
    Path,
    cog_filtered_df,
    cog_slider,
    io,
    mo,
    np,
    pd,
    pickle,
):
    if cog_filtered_df.empty or cog_slider is None:
        cog_inspect_view = mo.md("No frames to inspect.")
    else:
        c_row = cog_filtered_df.iloc[cog_slider.value]

        def c_fmt_float(val):
            if val is None or pd.isna(val):
                return "N/A"
            return f"{float(val):.1f}"

        # Metadata Table
        c_metadata_table = mo.md(f"""
        #### Frame: `{c_row['img_member'].split('/')[-1]}`

        | Parameter | Value |
        | --- | --- |
        | **Frame Index** | {c_row['frame_index']} |
        | **Date/Time** | {c_row['start_time']} |
        | **Instrument** | {c_row['instrument_name']} |
        | **Filter** | {c_row['filter_name']} |
        | **Exposure** | {c_fmt_float(c_row['exposure_duration'])} |
        | **COG Center** | ({c_fmt_float(c_row['cog_x'])}, {c_fmt_float(c_row['cog_y'])}) |
        | **COG Std (Confidence)** | {c_fmt_float(c_row['cog_std'])} |
        | **Flagged Bad?** | {"🔴 Yes" if c_row['flagged_bad'] == 1 else "🟢 No"} |
        """)

        # Image Display
        c_img_view = mo.md("*No pickle data found at path.*")
        c_pkl_path = c_row.get('pickle_path')
        if isinstance(c_pkl_path, str) and c_pkl_path and Path(c_pkl_path).exists():
            try:
                with open(c_pkl_path, 'rb') as c_f:
                    c_arr = pickle.load(c_f)

                # Percentile Normalization
                c_p1, c_p99 = np.percentile(c_arr, (1, 99))
                if c_p99 > c_p1:
                    c_arr_adj = np.clip(c_arr, c_p1, c_p99)
                    c_arr_adj = (c_arr_adj - c_p1) / (c_p99 - c_p1) * 255.0
                else:
                    c_arr_adj = c_arr.copy()

                c_img_pil = Image.fromarray(c_arr_adj.astype(np.uint8)).convert("RGB")
                c_draw = ImageDraw.Draw(c_img_pil)

                # Draw COG Center in Blue
                c_cx, c_cy = c_row['cog_x'], c_row['cog_y']
                if c_cx is not None and not pd.isna(c_cx) and c_cx >= 0 and c_cy is not None and not pd.isna(c_cy) and c_cy >= 0:
                    c_draw.ellipse([int(c_cx-5), int(c_cy-5), int(c_cx+5), int(c_cy+5)], fill="blue")

                c_buf = io.BytesIO()
                c_img_pil.save(c_buf, format='PNG')
                c_img_view = mo.image(src=c_buf.getvalue(), width=450)
            except Exception as e:
                c_img_view = mo.md(f"Error loading image: {str(e)}")

        cog_inspect_view = mo.hstack([c_metadata_table, c_img_view], justify="space-around", align="center")
    return (cog_inspect_view,)


@app.cell
def _(df, mo, plt):
    if df.empty:
        centering_chart = mo.md("")
    else:
        # Filter for frames where both Hough and COG were successfully calculated
        valid_both = df[(df['cog_x'] >= 0) & (df['saturn_center_x'] >= 0)].copy()

        _fig, (_ax1, _ax2) = plt.subplots(2, 1, figsize=(12, 8), sharex=True)

        if not valid_both.empty:
            valid_both['x_diff'] = valid_both['cog_x'] - valid_both['saturn_center_x']
            valid_both['y_diff'] = valid_both['cog_y'] - valid_both['saturn_center_y']

            # 1. Delta X
            _ax1.plot(valid_both['frame_index'], valid_both['x_diff'], label='COG X - Hough X', color='#1f77b4', alpha=0.8)
            # 2. Delta Y
            _ax2.plot(valid_both['frame_index'], valid_both['y_diff'], label='COG Y - Hough Y', color='#ff7f0e', alpha=0.8)
        else:
            _ax1.text(0.5, 0.5, "No overlap of valid Hough and COG data", ha='center', va='center')
            _ax2.text(0.5, 0.5, "No overlap of valid Hough and COG data", ha='center', va='center')

        # Draw vertical lines for flagged bad frames on both plots
        bad_frames = df[df['flagged_bad'] == 1]
        for idx in bad_frames['frame_index']:
            _ax1.axvline(x=idx, color='red', alpha=0.15, linestyle='--')
            _ax2.axvline(x=idx, color='red', alpha=0.15, linestyle='--')

        _ax1.set_ylabel("Delta X (px)")
        _ax1.set_title("Centering Discrepancy X (COG X - Hough X)")
        _ax1.legend(loc="upper left")
        _ax1.grid(True, alpha=0.3)

        _ax2.set_ylabel("Delta Y (px)")
        _ax2.set_xlabel("Frame Index")
        _ax2.set_title("Centering Discrepancy Y (COG Y - Hough Y)")
        _ax2.legend(loc="upper left")
        _ax2.grid(True, alpha=0.3)

        plt.tight_layout()
        centering_chart = mo.as_html(_fig)
        plt.close()
    return (centering_chart,)


@app.cell
def _(df, mo, plt):
    if df.empty:
        confidence_chart = mo.md("")
    else:
        _fig, (_ax1, _ax2) = plt.subplots(2, 1, figsize=(12, 7), sharex=True)

        # 1. Confidence
        _ax1.plot(df['frame_index'], df['cog_std'], color='#2ca02c', alpha=0.8, label='COG Std (Confidence Proxy)')
        thresh = df['cog_std'].quantile(0.1) if not df['cog_std'].isna().all() else 0
        _ax1.axhline(y=thresh, color='#d62728', linestyle=':', label=f'10th Percentile ({thresh:.1f}px)')
        _ax1.set_ylabel("Pixel Spread (px)")
        _ax1.set_title("COG Intensity Spread (Standard Deviation)")
        _ax1.legend(loc="upper left")
        _ax1.grid(True, alpha=0.3)

        # 2. Radii
        valid_r = df[df['saturn_radius'] > 0]
        invalid_r = df[df['saturn_radius'] <= 0]

        _ax2.scatter(valid_r['frame_index'], valid_r['saturn_radius'], color='#17becf', s=12, alpha=0.7, label='Hough Radius')
        if not invalid_r.empty:
            _ax2.scatter(invalid_r['frame_index'], [15] * len(invalid_r), color='#d62728', marker='x', s=15, label='Hough Failure')

        wa_frames = df[df['instrument_name'].str.contains('WIDE ANGLE', na=False)]
        if not wa_frames.empty:
            _ax2.scatter(wa_frames['frame_index'], wa_frames['saturn_radius'], facecolors='none', edgecolors='#e377c2', s=35, label='Wide Angle Frame')

        _ax2.set_ylabel("Radius (px)")
        _ax2.set_xlabel("Frame Index")
        _ax2.set_title("Saturn Hough Radius & Wide Angle Flagging")
        _ax2.legend(loc="upper left")
        _ax2.grid(True, alpha=0.3)

        plt.tight_layout()
        confidence_chart = mo.as_html(_fig)
        plt.close()
    return (confidence_chart,)


@app.cell
def _(df, mo, plt, sns):
    if df.empty:
        telemetry_chart = mo.md("")
    else:
        _fig, (_ax1, _ax2) = plt.subplots(1, 2, figsize=(14, 5))

        # 1. Filter Name vs COG Std Boxplot
        df_clean = df.dropna(subset=['filter_name', 'cog_std'])
        if not df_clean.empty:
            sns.boxplot(data=df_clean, x='filter_name', y='cog_std', hue='filter_name', ax=_ax1, palette='Set2', legend=False)
            plt.setp(_ax1.get_xticklabels(), rotation=45, ha='right')
            _ax1.set_title("Signal Strength (COG Std) by Optical Filter")
            _ax1.set_xlabel("Filter Name")
            _ax1.set_ylabel("COG Std (px)")
        else:
            _ax1.text(0.5, 0.5, "No filter data", ha='center', va='center')

        # 2. Exposure Duration
        _ax2.plot(df['frame_index'], df['exposure_duration'], color='#8c564b', alpha=0.7, marker='o', markersize=2)
        _ax2.set_ylabel("Exposure Duration (s)")
        _ax2.set_xlabel("Frame Index")
        _ax2.set_title("Camera Exposure Duration over Time")
        _ax2.grid(True, alpha=0.3)

        plt.tight_layout()
        telemetry_chart = mo.as_html(_fig)
        plt.close()
    return (telemetry_chart,)


@app.cell
def _(header):
    header
    return


@app.cell
def _():
    import os; [os.path.join(r, f) for r, d, fs in os.walk('.') for f in fs if f.endswith('.db') or 'voyager' in f]
    return


@app.cell
def _(mo, stat_cards):
    mo.vstack([
        mo.md("---"),
        mo.md("### 📊 Overall Statistics"),
        stat_cards
    ])
    return


@app.cell
def _(hough_inspect_view, hough_slider, mo, show_hough_failures):
    mo.vstack([
        mo.md("---"),
        mo.md("### 🔍 Interactive Hough Frame Inspector"),
        mo.md("Use this to inspect Hough circle fits (Red circle = Hough center and radius)."),
        mo.hstack([show_hough_failures], justify="start", gap=2),
        hough_slider if hough_slider is not None else mo.md(""),
        hough_inspect_view if hough_inspect_view is not None else mo.md("")
    ])
    return


@app.cell
def _(cog_inspect_view, cog_slider, mo, show_cog_failures):
    mo.vstack([
        mo.md("---"),
        mo.md("### 🔍 Interactive COG Frame Inspector"),
        mo.md("Use this to inspect Center of Gravity centroids (Blue dot = COG centroid)."),
        mo.hstack([show_cog_failures], justify="start", gap=2),
        cog_slider if cog_slider is not None else mo.md(""),
        cog_inspect_view if cog_inspect_view is not None else mo.md("")
    ])
    return


@app.cell
def _(centering_chart, mo):
    mo.vstack([
        mo.md("---"),
        mo.md("### 🎯 Centering Discrepancies (COG vs Hough)"),
        centering_chart
    ])
    return


@app.cell
def _(confidence_chart, mo):
    mo.vstack([
        mo.md("---"),
        mo.md("### 📏 Image Size and Confidence Metrics"),
        confidence_chart
    ])
    return


@app.cell
def _(mo, telemetry_chart):
    mo.vstack([
        mo.md("---"),
        mo.md("### 📡 Sensor Settings (Telemetry)"),
        telemetry_chart
    ])
    return


@app.cell
def _(df_reg, mo, pd, plt):
    if df_reg.empty:
        reg_plots = mo.md("No temporal registration data loaded yet. Run `inv temporal-registration` first.")
    else:
        # Create trajectories plot of dx and dy for different objectives
        _fig, (_ax1, _ax2, _ax3) = plt.subplots(3, 1, figsize=(14, 12), sharex=True)

        objectives = df_reg['objective_name'].unique()
        colors = ['#1f77b4', '#ff7f0e', '#2ca02c', '#d62728', '#9467bd']

        pivot_dx = df_reg.pivot(index='start_time_n', columns='objective_name', values='dx')
        pivot_dy = df_reg.pivot(index='start_time_n', columns='objective_name', values='dy')

        # Plot dx trajectories
        for i, obj in enumerate(objectives):
            subset = df_reg[df_reg['objective_name'] == obj]
            _ax1.plot(subset['date'], subset['dx'], label=obj, color=colors[i % len(colors)], alpha=0.7)
        _ax1.set_ylabel("dx (pixels)")
        _ax1.set_title("X Alignment Offsets (dx) by Objective")
        _ax1.legend(loc="upper left")
        _ax1.grid(True, alpha=0.3)

        # Plot dy trajectories
        for i, obj in enumerate(objectives):
            subset = df_reg[df_reg['objective_name'] == obj]
            _ax2.plot(subset['date'], subset['dy'], label=obj, color=colors[i % len(colors)], alpha=0.7)
        _ax2.set_ylabel("dy (pixels)")
        _ax2.set_title("Y Alignment Offsets (dy) by Objective")
        _ax2.legend(loc="upper left")
        _ax2.grid(True, alpha=0.3)

        # Plot std dev of dx and dy (disagreement between objectives)
        dx_std = pivot_dx.std(axis=1)
        dy_std = pivot_dy.std(axis=1)

        _ax3.plot(pd.to_datetime(dx_std.index), dx_std, label="Std(dx) between objectives", color='#d62728', alpha=0.7)
        _ax3.plot(pd.to_datetime(dy_std.index), dy_std, label="Std(dy) between objectives", color='#e377c2', alpha=0.7)
        _ax3.set_ylabel("Disagreement (pixels)")
        _ax3.set_xlabel("Observation Date")
        _ax3.set_title("Objective Function Disagreement (Standard Deviation)")
        _ax3.legend(loc="upper left")
        _ax3.grid(True, alpha=0.3)

        plt.tight_layout()
        reg_plots = mo.as_html(_fig)
        plt.close()
    return


if __name__ == "__main__":
    app.run()
