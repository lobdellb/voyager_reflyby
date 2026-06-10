import marimo

__generated_with = "0.23.9"
app = marimo.App(width="full")


@app.cell
def _():
    import io
    import sqlite3
    import pickle
    import numpy as np
    import pandas as pd
    import matplotlib.pyplot as plt
    import seaborn as sns
    from pathlib import Path
    from datetime import datetime
    from PIL import Image, ImageDraw
    import marimo as mo

    return Image, ImageDraw, Path, io, mo, np, pd, pickle, plt, sqlite3


@app.cell
def _(Path, pd, sqlite3):
    try:
        # Check standard paths relative to source file
        _root = Path(__file__).resolve().parent.parent.parent
    except NameError:
        _root = Path.cwd().parent.parent if Path.cwd().name == "analysis" else Path.cwd()

    db_path = _root / "data/cache/voyager_cache.sqlite"

    if not db_path.exists():
        db_error = f"Database not found at {db_path}."
        df_reg = pd.DataFrame()
        df_reg_2step = pd.DataFrame()
        df_reg_bw = pd.DataFrame()
        df_analysis = pd.DataFrame()
    else:
        db_error = None
        conn = sqlite3.connect(str(db_path))
        try:
            df_reg = pd.read_sql_query("SELECT * FROM temporal_registration", conn)
            df_reg_2step = pd.read_sql_query("SELECT * FROM temporal_registration_2step", conn)
            df_reg_bw = pd.read_sql_query("SELECT * FROM temporal_registration_backward", conn)
            df_analysis = pd.read_sql_query(
                """
                SELECT 
                    m.img_member, 
                    m.pickle_path, 
                    m.start_time, 
                    m.instrument_name, 
                    m.filter_name, 
                    m.exposure_duration, 
                    a.cog_x, 
                    a.cog_y, 
                    a.saturn_center_x, 
                    a.saturn_center_y, 
                    a.saturn_radius 
                FROM image_metadata m 
                LEFT JOIN image_analysis a USING (img_member) 
                WHERE m.is_target = 1
                """,
                conn
            )
        except Exception as e:
            df_reg = pd.DataFrame()
            df_reg_2step = pd.DataFrame()
            df_reg_bw = pd.DataFrame()
            df_analysis = pd.DataFrame()
            db_error = f"Error reading tables: {e}. Please run `inv diagnose-failures` first."
        finally:
            conn.close()
    return db_error, df_analysis, df_reg, df_reg_2step, df_reg_bw


@app.cell
def _(db_error, df_analysis, df_reg, df_reg_2step, df_reg_bw, np, pd):
    if db_error or df_reg.empty or df_reg_2step.empty or df_reg_bw.empty:
        processed_df = pd.DataFrame()
        metrics_error = db_error or "Registration data is empty. Please run `inv temporal-registration` and `inv diagnose-failures`."
        ordered_frames = []
    else:
        metrics_error = None

        # Build COG and metadata lookup maps
        cog_x_map = df_analysis.set_index("img_member")["cog_x"].to_dict()
        cog_y_map = df_analysis.set_index("img_member")["cog_y"].to_dict()
        pickle_map = df_analysis.set_index("img_member")["pickle_path"].to_dict()
        instrument_map = df_analysis.set_index("img_member")["instrument_name"].to_dict()
        filter_map = df_analysis.set_index("img_member")["filter_name"].to_dict()
        exposure_map = df_analysis.set_index("img_member")["exposure_duration"].to_dict()

        # Ordered frames chronologically for sequence navigation
        df_sorted = df_analysis.sort_values("start_time").reset_index(drop=True)
        ordered_frames = df_sorted["img_member"].tolist()

        # Prepare 1-step registration DataFrame
        df1 = df_reg.copy()
        df1["cog_x_n"] = df1["frame_n_id"].map(cog_x_map)
        df1["cog_y_n"] = df1["frame_n_id"].map(cog_y_map)
        df1["cog_x_n1"] = df1["frame_n_plus_1_id"].map(cog_x_map)
        df1["cog_y_n1"] = df1["frame_n_plus_1_id"].map(cog_y_map)

        # Compute COG error (Keep calculations but commented out in visual summary)
        valid_cog = (
            df1["cog_x_n"].notna() & (df1["cog_x_n"] >= 0) &
            df1["cog_y_n"].notna() & (df1["cog_y_n"] >= 0) &
            df1["cog_x_n1"].notna() & (df1["cog_x_n1"] >= 0) &
            df1["cog_y_n1"].notna() & (df1["cog_y_n1"] >= 0)
        )
        df1["cog_error"] = np.nan
        dx_cog = df1.loc[valid_cog, "cog_x_n"] - df1.loc[valid_cog, "cog_x_n1"]
        dy_cog = df1.loc[valid_cog, "cog_y_n"] - df1.loc[valid_cog, "cog_y_n1"]
        df1.loc[valid_cog, "cog_error"] = np.sqrt(
            (df1.loc[valid_cog, "dx"] - dx_cog) ** 2 +
            (df1.loc[valid_cog, "dy"] - dy_cog) ** 2
        )

        # Prepare 2-step registration loop mapping
        # Loop closure: N -> N+1 -> N+2 vs N -> N+2
        df_n_to_n1 = df1[["frame_n_id", "frame_n_plus_1_id", "objective_name", "dx", "dy", "cog_error", "score", "score_gap", "is_best_on_search_boundary"]].rename(
            columns={"dx": "dx_n1", "dy": "dy_n1"}
        )

        df_n1_to_n2 = df1[["frame_n_id", "frame_n_plus_1_id", "objective_name", "dx", "dy"]].rename(
            columns={
                "frame_n_id": "frame_n_plus_1_id",
                "frame_n_plus_1_id": "frame_n_plus_2_id",
                "dx": "dx_n2",
                "dy": "dy_n2"
            }
        )

        df_n_to_n2 = df_reg_2step[["frame_n_id", "frame_n_plus_2_id", "objective_name", "dx", "dy"]].rename(
            columns={"dx": "dx_n2step", "dy": "dy_n2step"}
        )

        # Merge all together
        merged = pd.merge(df_n_to_n1, df_n1_to_n2, on=["frame_n_plus_1_id", "objective_name"])
        merged = pd.merge(merged, df_n_to_n2, on=["frame_n_id", "frame_n_plus_2_id", "objective_name"])

        merged["loop_error"] = np.sqrt(
            (merged["dx_n2step"] - (merged["dx_n1"] + merged["dx_n2"])) ** 2 +
            (merged["dy_n2step"] - (merged["dy_n1"] + merged["dy_n2"])) ** 2
        )

        # Forward-Backward Check
        df_fb = pd.merge(
            df1[["frame_n_id", "frame_n_plus_1_id", "objective_name", "dx", "dy"]].rename(columns={"dx": "dx_fw", "dy": "dy_fw"}),
            df_reg_bw[["frame_n_id", "frame_n_plus_1_id", "objective_name", "dx", "dy"]].rename(columns={"dx": "dx_bw", "dy": "dy_bw"}),
            on=["frame_n_id", "frame_n_plus_1_id", "objective_name"]
        )
        df_fb["fb_error"] = np.sqrt(
            (df_fb["dx_fw"] + df_fb["dx_bw"]) ** 2 +
            (df_fb["dy_fw"] + df_fb["dy_bw"]) ** 2
        )

        time_map = df_analysis.set_index("img_member")["start_time"].to_dict()
        merged["start_time_n"] = merged["frame_n_id"].map(time_map)

        # Merge loop_error and fb_error back to df1
        processed_df = pd.merge(
            df1,
            merged[["frame_n_id", "frame_n_plus_1_id", "objective_name", "loop_error"]],
            on=["frame_n_id", "frame_n_plus_1_id", "objective_name"],
            how="left"
        )
        processed_df = pd.merge(
            processed_df,
            df_fb[["frame_n_id", "frame_n_plus_1_id", "objective_name", "fb_error", "dx_bw", "dy_bw"]],
            on=["frame_n_id", "frame_n_plus_1_id", "objective_name"],
            how="left"
        )

        # Sort chronologically
        processed_df["start_time_n"] = processed_df["frame_n_id"].map(time_map)
        processed_df = processed_df.sort_values(["objective_name", "start_time_n"]).reset_index(drop=True)

        # Add sequential index per objective
        for _obj in processed_df["objective_name"].unique():
            _mask = processed_df["objective_name"] == _obj
            processed_df.loc[_mask, "pair_index"] = np.arange(_mask.sum())

    return (
        cog_x_map,
        cog_y_map,
        metrics_error,
        ordered_frames,
        pickle_map,
        processed_df,
    )


@app.cell
def _(metrics_error, mo):
    if metrics_error:
        _out = mo.md(f"### ❌ Initialization Error\n{metrics_error}")
    else:
        _out = mo.md("""
        # 🔍 Voyager Temporal Registration Failure Review Dashboard

        This dashboard lets you inspect and diagnose registration failures across all five alignment objective functions.
        Failures are detected using two complementary metrics:

        1. **Loop Closure Check**: Non-zero translation accumulation around $N \\rightarrow N+1 \\rightarrow N+2 \\rightarrow N$ loop ($>1.5$ px).
        2. **Forward-Backward Check**: Disagreement between forward alignment offset and backward alignment offset ($>1.0$ px).
        """)
    _out
    return


@app.cell
def _(mo, processed_df):
    if processed_df.empty:
        objective_dropdown = None
        filter_selector = None
        loop_thresh_input = None
        fb_thresh_input = None
        ui_controls = mo.md("")
    else:
        objectives = sorted(processed_df["objective_name"].unique())
        objective_dropdown = mo.ui.dropdown(
            options=objectives,
            value="signed_gradient" if "signed_gradient" in objectives else objectives[0],
            label="🎯 Alignment Objective"
        )
        filter_selector = mo.ui.dropdown(
            options=[
                "Loop Failures",
                "FB Failures",
                "Both Loop & FB",
                "Any Failure (Loop or FB)",
                "Show All Pairs"
            ],
            value="Any Failure (Loop or FB)",
            label="⚠️ Filter Pairs"
        )
        loop_thresh_input = mo.ui.number(
            start=0.0,
            stop=800.0,
            step=0.1,
            value=1.5,
            label="Loop Threshold (px)"
        )
        fb_thresh_input = mo.ui.number(
            start=0.0,
            stop=800.0,
            step=0.1,
            value=1.0,
            label="FB Threshold (px)"
        )
        ui_controls = mo.hstack([objective_dropdown, filter_selector, loop_thresh_input, fb_thresh_input], justify="start", gap=3)

    ui_controls
    return filter_selector, objective_dropdown, loop_thresh_input, fb_thresh_input, ui_controls


@app.cell
def _(filter_selector, objective_dropdown, processed_df, loop_thresh_input, fb_thresh_input):
    if (
        processed_df.empty
        or objective_dropdown is None
        or filter_selector is None
        or loop_thresh_input is None
        or fb_thresh_input is None
    ):
        filtered_df = processed_df
    else:
        _obj_val = objective_dropdown.value
        df_obj = processed_df[processed_df["objective_name"] == _obj_val].reset_index(drop=True)

        _loop_limit = loop_thresh_input.value
        _fb_limit = fb_thresh_input.value

        filter_val = filter_selector.value
        if filter_val == "Loop Failures":
            filtered_df = df_obj[df_obj["loop_error"] > _loop_limit].reset_index(drop=True)
        elif filter_val == "FB Failures":
            filtered_df = df_obj[df_obj["fb_error"] > _fb_limit].reset_index(drop=True)
        elif filter_val == "Both Loop & FB":
            filtered_df = df_obj[(df_obj["loop_error"] > _loop_limit) & (df_obj["fb_error"] > _fb_limit)].reset_index(drop=True)
        elif filter_val == "Any Failure (Loop or FB)":
            filtered_df = df_obj[(df_obj["loop_error"] > _loop_limit) | (df_obj["fb_error"] > _fb_limit)].reset_index(drop=True)
        else:
            filtered_df = df_obj

    return (filtered_df,)


@app.cell
def _(mo, objective_dropdown, plt, processed_df, loop_thresh_input, fb_thresh_input):
    if processed_df.empty or objective_dropdown is None or loop_thresh_input is None or fb_thresh_input is None:
        plot_view = mo.md("")
    else:
        _obj_val = objective_dropdown.value
        df_obj_plot = processed_df[processed_df["objective_name"] == _obj_val].sort_values("pair_index")
        
        _loop_limit = loop_thresh_input.value
        _fb_limit = fb_thresh_input.value

        fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(14, 8), sharex=True)

        # Plot Loop Closure Error
        ax1.plot(df_obj_plot["pair_index"], df_obj_plot["loop_error"], label="Loop Closure Error", color="#2ca02c", alpha=0.7)
        ax1.axhline(_loop_limit, color="red", linestyle="--", alpha=0.6, label=f"Failure Threshold ({_loop_limit}px)")
        ax1.set_ylabel("Loop Closure Error (px)")
        ax1.set_title(f"Loop Closure Consistency over time ({_obj_val})")
        ax1.legend(loc="upper left")
        ax1.grid(True, alpha=0.3)

        # Plot Forward-Backward Error
        ax2.plot(df_obj_plot["pair_index"], df_obj_plot["fb_error"], label="Forward-Backward Error", color="#e377c2", alpha=0.7)
        ax2.axhline(_fb_limit, color="red", linestyle="--", alpha=0.6, label=f"Failure Threshold ({_fb_limit}px)")
        ax2.set_ylabel("FB Agreement Error (px)")
        ax2.set_xlabel("Frame Pair Index")
        ax2.set_title(f"Forward-Backward Agreement over time ({_obj_val})")
        ax2.legend(loc="upper left")
        ax2.grid(True, alpha=0.3)

        plt.tight_layout()
        plot_view = mo.vstack([
            mo.md("### 📊 Metrics Time-Series"),
            mo.as_html(fig)
        ])
        plt.close()

    plot_view
    return plot_view,


@app.cell
def _(mo):
    get_index, set_index = mo.state(0)
    return get_index, set_index


@app.cell
def _(filtered_df, get_index, mo, set_index):
    if filtered_df.empty:
        slider = None
        prev_btn = None
        next_btn = None
        slider_view = mo.md("💡 *No pairs match the filter criteria.*")
    else:
        max_idx = len(filtered_df) - 1
        _curr_idx = get_index()
        # Clamp index if it exceeds maximum due to filter changes
        if _curr_idx > max_idx:
            _curr_idx = max_idx
            # Avoid setting state during render if not needed
            # set_index(max_idx) is handled safely by min() checks in reading cells

        slider = mo.ui.slider(
            start=0,
            stop=max_idx,
            step=1,
            value=_curr_idx,
            on_change=set_index,
            label="🔍 Pair Index in Filtered List"
        )

        prev_btn = mo.ui.button(
            label="◀ Previous",
            on_click=lambda _: set_index(max(0, get_index() - 1))
        )
        next_btn = mo.ui.button(
            label="Next ▶",
            on_click=lambda _: set_index(min(max_idx, get_index() + 1))
        )

        slider_view = mo.vstack([
            mo.md(f"**Found {len(filtered_df)} matching frame pairs**"),
            mo.hstack([prev_btn, slider, next_btn], align="center", justify="start", gap=2)
        ])

    slider_view
    return (slider,)


@app.cell(hide_code=True)
def _(
    Image,
    ImageDraw,
    Path,
    cog_x_map,
    cog_y_map,
    filtered_df,
    get_index,
    io,
    mo,
    np,
    ordered_frames,
    pickle,
    pickle_map,
    slider,
    processed_df,
    loop_thresh_input,
    fb_thresh_input,
):
    if filtered_df.empty or slider is None or loop_thresh_input is None or fb_thresh_input is None:
        inspector_view = mo.md("")
    else:
        _curr_idx = min(get_index(), len(filtered_df) - 1)
        row = filtered_df.iloc[_curr_idx]

        ref_id = row["frame_n_id"]
        mov_id = row["frame_n_plus_1_id"]

        # Filter ordered_frames to only registered frames for the current objective
        # to prevent gaps caused by intervening non-registered (e.g. narrow-angle) images
        _obj_name = row["objective_name"]
        _df_obj = processed_df[processed_df["objective_name"] == _obj_name]
        _obj_frames = set(_df_obj["frame_n_id"]).union(set(_df_obj["frame_n_plus_1_id"]))
        _ordered_frames = [f for f in ordered_frames if f in _obj_frames]

        # Identify sequence neighbors (N-1, N, N+1)
        try:
            _seq_idx = _ordered_frames.index(ref_id)
            prior_id = _ordered_frames[_seq_idx - 1] if _seq_idx > 0 else None
            following_id = mov_id
        except ValueError:
            prior_id = None
            following_id = mov_id

        prior_pkl = pickle_map.get(prior_id) if prior_id else None
        ref_pkl = pickle_map.get(ref_id)
        mov_pkl = pickle_map.get(mov_id)

        def fmt(val):
            return f"{float(val):.2f}" if val is not None and not np.isnan(val) else "N/A"

        loop_err_val = row.get("loop_error")
        fb_err_val = row.get("fb_error")

        loop_limit = loop_thresh_input.value
        fb_limit = fb_thresh_input.value

        loop_status = f"🔴 Failed (>{loop_limit}px)" if loop_err_val is not None and loop_err_val > loop_limit else "🟢 Passed"
        fb_status = f"🔴 Failed (>{fb_limit}px)" if fb_err_val is not None and fb_err_val > fb_limit else "🟢 Passed"

        meta_html = mo.md(f"""
        ### 📋 Pair Metadata & Diagnostic Scores

        | Parameter | Value |
        | --- | --- |
        | **Reference Frame ($N$)** | `{ref_id.split('/')[-1]}` |
        | **Moving Frame ($N+1$)** | `{mov_id.split('/')[-1]}` |
        | **Forward Offset (dx, dy)** | `({row['dx']}, {row['dy']})` |
        | **Backward Offset (dx, dy)** | `({fmt(row['dx_bw'])}, {fmt(row['dy_bw'])})` |
        | **Loop Closure Error ($E_{{\\text{{loop}}}}$)** | `{fmt(loop_err_val)} px` ({loop_status}) |
        | **FB Agreement Error ($E_{{\\text{{FB}}}}$)** | `{fmt(fb_err_val)} px` ({fb_status}) |
        | **Forward Score (Gap)** | `{fmt(row['score'])} ({fmt(row['score_gap'])})` |
        | **Boundary Hit?** | `{"🔴 Yes" if row['is_best_on_search_boundary'] == 1 else "🟢 No"}` |
        """)

        prior_img_view = mo.md("*N-1 frame not found*")
        ref_img_view = mo.md("*N frame not found*")
        mov_img_view = mo.md("*N+1 frame not found*")

        def process_image(pkl_path, dx=0, dy=0):
            with open(pkl_path, "rb") as f:
                arr = pickle.load(f)
            p1, p99 = np.percentile(arr, (1, 99))
            if p99 > p1:
                arr_adj = np.clip(arr, p1, p99)
                arr_adj = (arr_adj - p1) / (p99 - p1) * 255.0
            else:
                arr_adj = arr.copy()
            img_pil = Image.fromarray(arr_adj.astype(np.uint8)).convert("RGB")
            
            # Apply registration translation to simulate sequence stabilization alignment
            if dx != 0 or dy != 0:
                img_pil = img_pil.transform(img_pil.size, Image.AFFINE, (1, 0, -dx, 0, 1, -dy))
                
            buf = io.BytesIO()
            img_pil.save(buf, format="PNG")
            return mo.image(src=buf.getvalue(), width=360)
            
        # Get registration offset of prior -> ref to align N-1 relative to N
        dx_prev, dy_prev = 0, 0
        if prior_id:
            prior_rows = processed_df[
                (processed_df["frame_n_id"] == prior_id) & 
                (processed_df["frame_n_plus_1_id"] == ref_id) &
                (processed_df["objective_name"] == row["objective_name"])
            ]
            if not prior_rows.empty:
                prior_row = prior_rows.iloc[0]
                dx_prev = -prior_row["dx"]
                dy_prev = -prior_row["dy"]
                
        try:
            if isinstance(prior_pkl, str) and prior_pkl.strip() and Path(prior_pkl).exists():
                prior_img_view = process_image(prior_pkl, dx_prev, dy_prev)
        except Exception as e:
            prior_img_view = mo.md(f"Error rendering prior: {e}")
            
        try:
            if isinstance(ref_pkl, str) and ref_pkl.strip() and Path(ref_pkl).exists():
                ref_img_view = process_image(ref_pkl, 0, 0)
        except Exception as e:
            ref_img_view = mo.md(f"Error rendering faulty: {e}")
            
        try:
            if isinstance(mov_pkl, str) and mov_pkl.strip() and Path(mov_pkl).exists():
                mov_img_view = process_image(mov_pkl, row['dx'], row['dy'])
        except Exception as e:
            mov_img_view = mo.md(f"Error rendering following: {e}")

        # Two-column layout: sequence inspection on the left, metadata on the right
        # This prevents vertical overflow and fits perfectly on full-width screens
        left_column = mo.vstack([
            mo.md("### 📸 3-Frame Sequential Inspection"),
            mo.md("Inspect sequence: **Prior ($N-1$)**, **Reviewing ($N$)** (unshifted), and **Following ($N+1$)** (stabilized)."),
            mo.hstack([
                mo.vstack([mo.md("#### Prior ($N-1$)"), prior_img_view]),
                mo.vstack([mo.md("#### Reviewing ($N$)"), ref_img_view]),
                mo.vstack([mo.md("#### Following ($N+1$)"), mov_img_view])
            ], justify="start", gap=2)
        ], align="start")
        
        right_column = mo.vstack([
            meta_html
        ])
        
        inspector_view = mo.hstack([left_column, right_column], justify="start", align="start", gap=4)

    inspector_view
    return inspector_view


if __name__ == "__main__":
    app.run()
