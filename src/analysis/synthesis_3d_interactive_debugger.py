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
    import os
    
    # Import synthesis functions from voyager_flyby package
    from voyager_flyby.synthesis import (
        render_saturn_model,
        fit_synthesis_3d_to_frame,
        evaluate_synthesis_fit,
        get_gradients,
    )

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
        os,
        render_saturn_model,
        fit_synthesis_3d_to_frame,
        evaluate_synthesis_fit,
        get_gradients,
    )


@app.cell
def _(Path, datetime, pd, sqlite3):
    # Determine workspace root path
    try:
        _root = Path(__file__).resolve().parent.parent.parent
    except NameError:
        _root = Path.cwd().parent.parent if Path.cwd().name == "analysis" else Path.cwd()

    db_path = _root / "data/cache/voyager_cache.sqlite"
    if not db_path.exists():
        df = pd.DataFrame()
        db_error = f"Database not found at {db_path}. Please build the database first."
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
                a.synth3d_center_x,
                a.synth3d_center_y,
                a.synth3d_radius,
                a.synth3d_ring_inclination,
                a.synth3d_ring_roll,
                a.synth3d_illum_azimuth,
                a.synth3d_illum_phase,
                a.synth3d_trunc_left,
                a.synth3d_trunc_right,
                a.synth3d_trunc_top,
                a.synth3d_trunc_bottom,
                g.observer_ring_elevation_deg,
                g.phase_angle_deg,
                g.resolution_km_per_px
            FROM image_metadata m
            LEFT JOIN image_analysis a USING (img_member)
            LEFT JOIN images i ON i.file_path = m.img_member
            LEFT JOIN image_geometry g USING (image_id)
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
        
        # Numeric conversions for synthesis params
        for col in [
            'synth3d_center_x', 'synth3d_center_y', 'synth3d_radius', 'synth3d_ring_inclination',
            'synth3d_ring_roll', 'synth3d_illum_azimuth', 'synth3d_illum_phase',
            'synth3d_trunc_left', 'synth3d_trunc_right', 'synth3d_trunc_top', 'synth3d_trunc_bottom',
            'observer_ring_elevation_deg', 'phase_angle_deg', 'resolution_km_per_px'
        ]:
            df[col] = pd.to_numeric(df[col], errors='coerce')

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
def _(mo):
    # Frame selection state
    get_index, set_index = mo.state(0)
    # State for storing the live optimization results
    get_opt_data, set_opt_data = mo.state(None)
    return get_index, set_index, get_opt_data, set_opt_data


@app.cell
def _(df, get_index, mo, set_index):
    if df.empty:
        slider_view = mo.md("No data loaded.")
        frame_slider = None
        btn_prev_10 = None
        btn_prev_1 = None
        btn_next_1 = None
        btn_next_10 = None
    else:
        max_idx = len(df) - 1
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

        # Standard state updates using lambdas so Marimo tracks state context correctly
        btn_prev_10 = mo.ui.button(
            label="⏪ -10",
            on_click=lambda _: set_index(lambda val: max(0, val - 10))
        )
        btn_prev_1 = mo.ui.button(
            label="◀ -1",
            on_click=lambda _: set_index(lambda val: max(0, val - 1))
        )
        btn_next_1 = mo.ui.button(
            label="+1 ▶",
            on_click=lambda _: set_index(lambda val: min(max_idx, val + 1))
        )
        btn_next_10 = mo.ui.button(
            label="+10 ⏩",
            on_click=lambda _: set_index(lambda val: min(max_idx, val + 10))
        )

        slider_view = mo.hstack([
            btn_prev_10,
            btn_prev_1,
            frame_slider,
            btn_next_1,
            btn_next_10
        ], justify="center", align="center", gap=2)

    # Returning the navigation buttons allows Marimo to register their click handlers in the frontend
    return frame_slider, slider_view, btn_prev_10, btn_prev_1, btn_next_1, btn_next_10


@app.cell
def _(df, frame_slider, mo, slider_view):
    if df.empty or frame_slider is None:
        page_header = mo.md("No frame selected.")
    else:
        _row = df.iloc[frame_slider.value]
        _info = mo.md(
            f"### Selected Frame Details\n"
            f"**Flyby Index**: {_row['frame_index']} | "
            f"**File**: `{_row['img_member'].split('/')[-1]}`\n\n"
            f"**Time**: `{_row['start_time']}` | "
            f"**Filter**: `{_row['filter_name']}` | "
            f"**Instrument**: `{_row['instrument_name']}`"
        )

        page_header = mo.vstack([
            mo.md("# 🪐 Saturn Synthesis Interactive Optimizer & Debugger"),
            mo.md("This clean, single-purpose interface lets you run the live optimization workflow on a selected frame and inspect alignment results and metrics."),
            mo.md("<hr>"),
            mo.md("### 📸 Image Selection"),
            slider_view,
            _info,
            mo.md("<br><hr>")
        ])
    
    page_header
    return page_header,


@app.cell
def _(mo):
    # Live optimizer controls
    run_btn = mo.ui.run_button(label="🚀 Run live optimization workflow")
    fit_pass_select = mo.ui.radio(
        options=["Pass 1 (11-parameter fit)", "Pass 2 (7-parameter fit with fixed angles)"],
        value="Pass 1 (11-parameter fit)",
        label="Select Fit Pass Mode"
    )
    
    zncc_weight_slider = mo.ui.slider(start=0.0, stop=1.0, step=0.1, value=0.5, label="ZNCC (Pixels) Weight")
    
    debugger_controls = mo.md(
        "### ⚙️ Optimizer Settings\n"
        "Select a fit pass mode and click the button to run the optimizer on the currently selected frame. "
        "This runs in real-time, collecting iteration history, boundary penalties, and grid-search logs."
    )
    
    controls_view = mo.vstack([
        debugger_controls,
        mo.hstack([fit_pass_select, zncc_weight_slider, run_btn], align="center", gap=4),
        mo.md("<br>")
    ])
    controls_view
    return run_btn, fit_pass_select, zncc_weight_slider, controls_view


@app.cell
def _(
    run_btn,
    fit_pass_select,
    zncc_weight_slider,
    df,
    frame_slider,
    fit_synthesis_3d_to_frame,
    np,
    pickle,
    os,
    set_opt_data,
):
    if not run_btn.value:
        set_opt_data(None)
        runner_view = mo.md("*Waiting for user to run the optimizer...*")
    else:
        if df.empty or frame_slider is None:
            runner_view = mo.md("❌ No active frame selected.")
        else:
            _is_pass2 = "Pass 2" in fit_pass_select.value
            _row = df.iloc[frame_slider.value]
            _pkl_path = _row['pickle_path']
            
            if not _pkl_path or not os.path.exists(_pkl_path):
                runner_view = mo.md(f"❌ Image pickle not found at `{_pkl_path}`.")
            else:
                # 1. Load raw image array
                with open(_pkl_path, "rb") as _f:
                    _arr = pickle.load(_f)
                
                # 2. Extract priors
                _prior_x = _row.get("spring_center_x")
                if _prior_x is None or _prior_x < 0 or np.isnan(_prior_x):
                    _prior_x = _row.get("saturn_center_x")
                    if _prior_x is None or _prior_x < 0 or np.isnan(_prior_x):
                        _prior_x = _row.get("cog_x")
                        if _prior_x is None or _prior_x < 0 or np.isnan(_prior_x):
                            _prior_x = 500.0
                _prior_y = _row.get("spring_center_y")
                if _prior_y is None or _prior_y < 0 or np.isnan(_prior_y):
                    _prior_y = _row.get("saturn_center_y")
                    if _prior_y is None or _prior_y < 0 or np.isnan(_prior_y):
                        _prior_y = _row.get("cog_y")
                        if _prior_y is None or _prior_y < 0 or np.isnan(_prior_y):
                            _prior_y = 500.0
                _prior_r = _row.get("saturn_radius")
                if _prior_r is None or _prior_r <= 0 or np.isnan(_prior_r):
                    _prior_r = 100.0
                
                # Determine fixed angles (inc and phase only) from DB
                _f_inc = np.radians(75.0)
                if not pd.isna(_row.get('observer_ring_elevation_deg')):
                    _f_inc = np.pi/2 - np.radians(_row['observer_ring_elevation_deg'])
                
                _f_ph = np.radians(30.0)
                if not pd.isna(_row.get('phase_angle_deg')):
                    _f_ph = np.radians(_row['phase_angle_deg'])
                
                # If Pass 2, extract initial roll and az, else 0
                _prior_roll = 0.0
                _prior_az = 0.0
                if _is_pass2:
                    if not pd.isna(_row.get('synth3d_ring_roll')): _prior_roll = float(_row['synth3d_ring_roll'])
                    if not pd.isna(_row.get('synth3d_illum_azimuth')): _prior_az = float(_row['synth3d_illum_azimuth'])
                
                _fixed_angles = [float(_f_inc), float(_prior_roll), float(_prior_az), float(_f_ph)]
                
                # 3. Run optimizer with return_history=True
                _fit_res, _history = fit_synthesis_3d_to_frame(
                    _arr, _prior_x, _prior_y, _prior_r,
                    prior_inc=_fixed_angles[0],
                    prior_roll=_prior_roll,
                    fixed_az=_prior_az,
                    fixed_ph=_fixed_angles[3],
                    return_history=True,
                    zncc_weight=zncc_weight_slider.value
                )
                
                # 4. Save results to state
                set_opt_data({
                    "fit_res": _fit_res,
                    "history": _history,
                    "prior_x": _prior_x,
                    "prior_y": _prior_y,
                    "prior_r": _prior_r,
                    "is_pass2": _is_pass2,
                    "fixed_angles": _fixed_angles,
                    "zncc_weight": zncc_weight_slider.value,
                    "arr": _arr
                })
                runner_view = mo.md("✅ **Optimization complete!** Fit details and diagnostics are rendered below.")
                
    runner_view
    return runner_view,


@app.cell
def _(get_opt_data, render_saturn_model, Image, ImageDraw, io, mo, np):
    # Fit Quality Side-By-Side Visuals
    _data = get_opt_data()
    if _data is None:
        visuals_view = mo.md("")
    else:
        _fit_res = _data["fit_res"]
        _history = _data["history"]
        _arr = _data["arr"]
        
        _xmin, _xmax, _ymin, _ymax = _history["crop_coords"]
        _crop_w = _xmax - _xmin
        _crop_h = _ymax - _ymin
        
        _real_crop = _arr[_ymin:_ymax, _xmin:_xmax]
        
        # Render final fit model
        _final_params = [
            _fit_res["synth3d_center_x"] - _xmin,
            _fit_res["synth3d_center_y"] - _ymin,
            _fit_res["synth3d_radius"],
            _fit_res["synth3d_ring_inclination"],
            _fit_res["synth3d_ring_roll"],
            _fit_res["synth3d_illum_azimuth"],
            _fit_res["synth3d_illum_phase"],
            _fit_res["synth3d_trunc_left"] - _xmin,
            _fit_res["synth3d_trunc_right"] - _xmin,
            _fit_res["synth3d_trunc_top"] - _ymin,
            _fit_res["synth3d_trunc_bottom"] - _ymin
        ]
        _final_synth_arr = render_saturn_model(_final_params, _crop_w, _crop_h)
        
        # Normalize raw crop for overlay rendering
        _p1, _p99 = np.percentile(_real_crop, (1, 99))
        _crop_norm = np.clip(_real_crop, _p1, _p99)
        _crop_norm = (_crop_norm - _p1) / (_p99 - _p1 + 1e-8) * 255.0
        
        _img_crop_raw = Image.fromarray(_crop_norm.astype(np.uint8)).convert("RGB")
        
        # Draw overlays (with coordinates sorted to prevent PIL ValueError)
        def _draw_overlays(_im, _cx, _cy, _rad, _ring_inc, _ring_roll, _tl, _tt, _tr, _tb):
            _im_copy = _im.copy()
            _draw = ImageDraw.Draw(_im_copy)
            _draw.ellipse([_cx - _rad, _cy - _rad, _cx + _rad, _cy + _rad], outline=(0, 255, 0), width=2)
            _r_in = 1.11 * _rad
            _r_out = 2.27 * _rad
            def _get_ring_pts_local(_r_val):
                _pts = []
                for _theta in np.linspace(0, 2 * np.pi, 100):
                    _px = _r_val * (np.cos(_theta) * (-np.sin(_ring_roll)) - np.sin(_theta) * np.cos(_ring_inc) * np.cos(_ring_roll))
                    _py = _r_val * (np.cos(_theta) * np.cos(_ring_roll) - np.sin(_theta) * np.cos(_ring_inc) * np.sin(_ring_roll))
                    _pts.append((_cx + _px, _cy + _py))
                return _pts
            _draw.polygon(_get_ring_pts_local(_r_out), outline=(0, 255, 255))
            _draw.polygon(_get_ring_pts_local(_r_in), outline=(0, 255, 255))
            
            # Handle None or NaN values and sort coordinates to guarantee x0 <= x1 and y0 <= y1
            _tl_val = 0.0 if (_tl is None or np.isnan(_tl)) else _tl
            _tr_val = float(_crop_w) if (_tr is None or np.isnan(_tr)) else _tr
            _tt_val = 0.0 if (_tt is None or np.isnan(_tt)) else _tt
            _tb_val = float(_crop_h) if (_tb is None or np.isnan(_tb)) else _tb

            _x0, _x1 = min(_tl_val, _tr_val), max(_tl_val, _tr_val)
            _y0, _y1 = min(_tt_val, _tb_val), max(_tt_val, _tb_val)
            _draw.rectangle([_x0, _y0, _x1, _y1], outline=(255, 0, 0), width=2)
            return _im_copy

        _img_final_overlay = _draw_overlays(
            _img_crop_raw,
            _final_params[0], _final_params[1], _final_params[2],
            _final_params[3], _final_params[4],
            _final_params[7], _final_params[9], _final_params[8], _final_params[10]
        )
        
        def _pil_to_bytes(_im):
            _b = io.BytesIO()
            _im.save(_b, format="JPEG")
            return _b.getvalue()
        
        _final_overlay_bytes = _pil_to_bytes(_img_final_overlay)
        _img_final_model = Image.fromarray((np.clip(_final_synth_arr, 0.0, 1.0) * 255.0).astype(np.uint8)).convert("RGB")
        _final_model_bytes = _pil_to_bytes(_img_final_model)
        
        visuals_view = mo.vstack([
            mo.md("### 🖼️ Fit Quality Side-By-Side"),
            mo.hstack([
                mo.vstack([mo.md("**Raw Image with Fit Line Overlay**"), mo.image(_final_overlay_bytes)]),
                mo.vstack([mo.md("**Rendered Synthesis Model**"), mo.image(_final_model_bytes)])
            ], justify="space-around"),
            mo.md("<br>")
        ])
        
    visuals_view
    return visuals_view,


@app.cell
def _(get_opt_data, evaluate_synthesis_fit, get_gradients, mo, np):
    # Fit diagnostics values and parameters comparison table
    _data = get_opt_data()
    if _data is None:
        summary_table = mo.md("")
    else:
        _fit_res = _data["fit_res"]
        _history = _data["history"]
        _prior_x = _data["prior_x"]
        _prior_y = _data["prior_y"]
        _prior_r = _data["prior_r"]
        _is_pass2 = _data["is_pass2"]
        _fixed_angles = _data["fixed_angles"]
        _zncc_weight = _data.get("zncc_weight", 0.5)
        _arr = _data["arr"]
        
        _xmin, _xmax, _ymin, _ymax = _history["crop_coords"]
        _crop_w = _xmax - _xmin
        _crop_h = _ymax - _ymin
        
        _init_params = [
            _prior_x - _xmin, _prior_y - _ymin, _prior_r,
            _fixed_angles[0] if _is_pass2 else np.radians(15.0),
            _fixed_angles[1] if _is_pass2 else 0.0,
            _fixed_angles[2] if _is_pass2 else 0.0,
            _fixed_angles[3] if _is_pass2 else np.radians(30.0),
            0.0, float(_crop_w), 0.0, float(_crop_h)
        ]
        
        _grid_results = _history.get("grid_results", [])
        if not _is_pass2 and _grid_results:
            _best_grid = min(_grid_results, key=lambda _x: _x["loss"])
            _init_params[3] = _best_grid["inc"]
            _init_params[4] = _best_grid["roll"]
            
        _real_crop = _arr[_ymin:_ymax, _xmin:_xmax]
        _real_gx, _real_gy = get_gradients(_real_crop)
        _init_loss = evaluate_synthesis_fit(_init_params, _real_crop, _real_gx, _real_gy, zncc_weight=_zncc_weight)
        
        _iter_hist = _history["iteration_history"]
        
        summary_table = mo.vstack([
            mo.md("### 📊 Parameter Fit Analysis"),
            mo.md(f"**Iterations**: {len(_iter_hist)} | **ZNCC Weight**: {_zncc_weight:.2f}"),
            mo.md(
                f"| Parameter | Initial Value (Prior) | Optimized Value | Absolute Change |\n"
                f"| --- | --- | --- | --- |\n"
                f"| Center X | {_prior_x:.2f} | {_fit_res['synth3d_center_x']:.2f} | {_fit_res['synth3d_center_x'] - _prior_x:+.2f} px |\n"
                f"| Center Y | {_prior_y:.2f} | {_fit_res['synth3d_center_y']:.2f} | {_fit_res['synth3d_center_y'] - _prior_y:+.2f} px |\n"
                f"| Radius ($R$) | {_prior_r:.2f} | {_fit_res['synth3d_radius']:.2f} | {_fit_res['synth3d_radius'] - _prior_r:+.2f} px |\n"
                f"| Inclination ($i$) | {np.degrees(_init_params[3]):.2f}° | {np.degrees(_fit_res['synth3d_ring_inclination']):.2f}° | {np.degrees(_fit_res['synth3d_ring_inclination'] - _init_params[3]):+.2f}° |\n"
                f"| Roll ($\\alpha$) | {np.degrees(_init_params[4]):.2f}° | {np.degrees(_fit_res['synth3d_ring_roll']):.2f}° | {np.degrees(_fit_res['synth3d_ring_roll'] - _init_params[4]):+.2f}° |\n"
                f"| Sun Azimuth ($\\phi$) | {np.degrees(_init_params[5]):.2f}° | {np.degrees(_fit_res['synth3d_illum_azimuth']):.2f}° | {np.degrees(_fit_res['synth3d_illum_azimuth'] - _init_params[5]):+.2f}° |\n"
                f"| Sun Phase ($\\theta$) | {np.degrees(_init_params[6]):.2f}° | {np.degrees(_fit_res['synth3d_illum_phase']):.2f}° | {np.degrees(_fit_res['synth3d_illum_phase'] - _init_params[6]):+.2f}° |\n"
                f"| Loss / Score | {_init_loss:.4f} | {-_fit_res['score_3d']:.4f} | {-_fit_res['score_3d'] - _init_loss:+.4f} |\n"
            ),
            mo.md("<br>")
        ])
        
    summary_table
    return summary_table,


@app.cell
def _(get_opt_data, io, mo, np, plt):
    # Parameter and loss convergence curves
    _data = get_opt_data()
    if _data is None:
        curves_view = mo.md("")
    else:
        _history = _data["history"]
        _prior_x = _data["prior_x"]
        _prior_y = _data["prior_y"]
        _prior_r = _data["prior_r"]
        
        _iter_hist = _history["iteration_history"]
        _losses = [_step["loss"] for _step in _iter_hist]
        
        _fig, _axes = plt.subplots(2, 2, figsize=(14, 10))
        
        # A. Loss over iterations
        _axes[0, 0].plot(_losses, marker='o', color='purple')
        _axes[0, 0].set_title("Objective Loss Convergence")
        _axes[0, 0].set_xlabel("Iteration")
        _axes[0, 0].set_ylabel("Loss (Neg. Corr + Trunc Penalty)")
        _axes[0, 0].grid(True)
        
        # B. Center coordinate corrections over iterations
        _xmin, _xmax, _ymin, _ymax = _history["crop_coords"]
        _cx_steps = [_step["params"][0] + _xmin for _step in _iter_hist]
        _cy_steps = [_step["params"][1] + _ymin for _step in _iter_hist]
        _axes[0, 1].plot(_cx_steps, label="Center X", marker='o', color='blue')
        _axes[0, 1].plot(_cy_steps, label="Center Y", marker='s', color='orange')
        _axes[0, 1].axhline(y=_prior_x, color='blue', linestyle='--', alpha=0.5, label="Prior X")
        _axes[0, 1].axhline(y=_prior_y, color='orange', linestyle='--', alpha=0.5, label="Prior Y")
        _axes[0, 1].set_title("Saturn Center Convergence")
        _axes[0, 1].set_xlabel("Iteration")
        _axes[0, 1].set_ylabel("Absolute Pixel Coord")
        _axes[0, 1].legend()
        _axes[0, 1].grid(True)
        
        # C. Radius step history
        _r_steps = [_step["params"][2] for _step in _iter_hist]
        _axes[1, 0].plot(_r_steps, marker='d', color='green')
        _axes[1, 0].axhline(y=_prior_r, color='gray', linestyle='--', alpha=0.5, label="Prior R")
        _axes[1, 0].axhline(y=_prior_r * 0.9, color='red', linestyle=':', alpha=0.5, label="Bound Min (0.9x)")
        _axes[1, 0].axhline(y=_prior_r * 1.1, color='red', linestyle=':', alpha=0.5, label="Bound Max (1.1x)")
        _axes[1, 0].set_title("Radius Convergence")
        _axes[1, 0].set_xlabel("Iteration")
        _axes[1, 0].set_ylabel("Radius (px)")
        _axes[1, 0].legend()
        _axes[1, 0].grid(True)
        
        # D. Truncation boundary history
        _tl_steps = [_step["params"][7] for _step in _iter_hist]
        _tr_steps = [_step["params"][8] for _step in _iter_hist]
        _tt_steps = [_step["params"][9] for _step in _iter_hist]
        _tb_steps = [_step["params"][10] for _step in _iter_hist]
        
        _crop_w = _xmax - _xmin
        _crop_h = _ymax - _ymin
        
        _axes[1, 1].plot(np.array(_tl_steps) / _crop_w, label="Left (norm)", color='red')
        _axes[1, 1].plot((_crop_w - np.array(_tr_steps)) / _crop_w, label="Right (norm diff)", color='darkred')
        _axes[1, 1].plot(np.array(_tt_steps) / _crop_h, label="Top (norm)", color='coral')
        _axes[1, 1].plot((_crop_h - np.array(_tb_steps)) / _crop_h, label="Bottom (norm diff)", color='brown')
        _axes[1, 1].set_title("Truncation Boundary Shrinkage (0 is outer crop)")
        _axes[1, 1].set_xlabel("Iteration")
        _axes[1, 1].set_ylabel("Offset Ratio")
        _axes[1, 1].legend()
        _axes[1, 1].grid(True)
        
        plt.tight_layout()
        _buf_opt = io.BytesIO()
        plt.savefig(_buf_opt, format="png", dpi=120)
        _buf_opt.seek(0)
        plt.close()
        
        curves_view = mo.vstack([
            mo.md("### 📈 Iteration Convergence Curves"),
            mo.image(_buf_opt.getvalue()),
            mo.md("<br>")
        ])
        
    curves_view
    return curves_view,


@app.cell
def _(get_opt_data, io, mo, np, plt, sns):
    # Coarse grid search heatmap (Pass 1 only)
    _data = get_opt_data()
    if _data is None:
        grid_view = mo.md("")
    else:
        _history = _data["history"]
        _is_pass2 = _data["is_pass2"]
        
        _grid_results = _history.get("grid_results", [])
        if _is_pass2 or not _grid_results:
            grid_view = mo.md("")
        else:
            _rolls = sorted(list(set([_res["roll"] for _res in _grid_results])))
            _incs = sorted(list(set([_res["inc"] for _res in _grid_results])))
            
            _grid_matrix = np.zeros((len(_incs), len(_rolls)))
            for _res in _grid_results:
                _r_idx = _rolls.index(_res["roll"])
                _i_idx = _incs.index(_res["inc"])
                _grid_matrix[_i_idx, _r_idx] = _res["loss"]
            
            _fig_grid, _ax_grid = plt.subplots(figsize=(8, 4))
            sns.heatmap(
                _grid_matrix,
                annot=True,
                fmt=".4f",
                cmap="viridis_r",
                xticklabels=[f"{np.degrees(_r):.0f}°" for _r in _rolls],
                yticklabels=[f"{np.degrees(_i):.0f}°" for _i in _incs],
                ax=_ax_grid
            )
            _ax_grid.set_title("Pass 1 Coarse Grid Sweep Loss Map")
            _ax_grid.set_xlabel("Roll Angle")
            _ax_grid.set_ylabel("Inclination Angle")
            plt.tight_layout()
            
            _buf_grid = io.BytesIO()
            plt.savefig(_buf_grid, format="png", dpi=120)
            _buf_grid.seek(0)
            plt.close()
            
            grid_view = mo.vstack([
                mo.md("### 🌐 Coarse Grid Sweep Analysis"),
                mo.md("The optimizer evaluates 18 starting configurations (6 rolls x 3 inclinations) to find the correct global basin before running Powell local search. Below is the loss map (lower is better):"),
                mo.image(_buf_grid.getvalue()),
                mo.md("<br>")
            ])
            
    grid_view
    return grid_view,


if __name__ == "__main__":
    app.run()
