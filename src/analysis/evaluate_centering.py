import marimo

__generated_with = "0.14.16"
app = marimo.App(width="medium")

@app.cell
def _():
    import sqlite3
    import pandas as pd
    import numpy as np
    import matplotlib.pyplot as plt
    from datetime import datetime, timedelta, timezone
    from scipy.optimize import curve_fit
    from pathlib import Path
    from voyager_flyby.filters import TARGET_FILTER_SQL

    return sqlite3, pd, np, plt, datetime, timedelta, timezone, curve_fit, Path, TARGET_FILTER_SQL

@app.cell
def _(sqlite3, pd, np, datetime, timedelta, timezone, curve_fit, Path, TARGET_FILTER_SQL):
    # Model function from analyze_radius.py
    def radius_model(t, A, t0, B, C):
        return A / np.sqrt((t - t0)**2 + B) + C

    # Load data from the database
    try:
        _root = Path(__file__).resolve().parent.parent.parent
    except NameError:
        _root = Path.cwd().parent.parent if Path.cwd().name == "analysis" else Path.cwd()
    conn = sqlite3.connect(str(_root / "data/cache/voyager_cache.sqlite"))
    
    query = f"""
        SELECT
            m.start_time,
            a.saturn_radius,
            a.saturn_center_x,
            a.saturn_center_y,
            a.revised_saturn_radius,
            a.revised_saturn_center_x,
            a.revised_saturn_center_y,
            a.temporal_center_x,
            a.temporal_center_y
        FROM image_metadata m
        LEFT JOIN image_analysis a USING(img_member)
        WHERE m.is_target = 1 
          AND {TARGET_FILTER_SQL}
        ORDER BY m.start_time ASC
    """
    df = pd.read_sql_query(query, conn)
    conn.close()

    # Parse dates
    def parse_date(d_str):
        if not isinstance(d_str, str): return pd.NaT
        if d_str.endswith('Z'):
            d_str = d_str[:-1] + '+00:00'
        try:
            return datetime.fromisoformat(d_str)
        except:
            return pd.NaT
            
    df['date'] = df['start_time'].apply(parse_date)
    df = df.dropna(subset=['date']).sort_values('date').reset_index(drop=True)
    
    # Calculate days since start for the model
    start_date = df['date'].iloc[0]
    df['t_days'] = (df['date'] - start_date).dt.total_seconds() / 86400.0
    
    # Fit the model using the same logic as analyze_radius.py
    dt1 = datetime(1980, 8, 15, tzinfo=timezone.utc)
    dt2 = datetime(1980, 10, 23, tzinfo=timezone.utc)
    r1, r2 = 100, 600
    slope = (r2 - r1) / ((dt2 - dt1).total_seconds() / 86400.0)

    dt_exc_start = datetime(1980, 11, 3, tzinfo=timezone.utc)
    dt_exc_end = datetime(1980, 11, 23, tzinfo=timezone.utc)

    fit_mask = []
    for _, row in df.iterrows():
        d = row['date']
        r = row['saturn_radius']
        if pd.isna(r):
            fit_mask.append(False)
            continue
            
        line_r = r1 + slope * ((d - dt1).total_seconds() / 86400.0)
        valid = (r <= line_r)
        
        if d > dt_exc_start and d < dt_exc_end:
            valid = False
            
        fit_mask.append(valid)
        
    df_fit = df[fit_mask].copy()
    
    # initial guesses
    A0 = 1000
    if len(df_fit) > 0:
        t00 = df_fit['t_days'].iloc[np.argmax(df_fit['saturn_radius'])]
        B0 = 1.0
        C0 = np.percentile(df_fit['saturn_radius'], 5)
    else:
        t00, B0, C0 = 0, 1.0, 0
        
    p0 = [A0, t00, B0, C0]
    
    try:
        params, cov = curve_fit(
            radius_model,
            df_fit['t_days'],
            df_fit['saturn_radius'],
            p0=p0,
            bounds=([0, df_fit['t_days'].min() if len(df_fit) else 0, 1e-6, -np.inf],
                    [np.inf, df_fit['t_days'].max() if len(df_fit) else 1, np.inf, np.inf])
        )
        fit_params = params
    except Exception as e:
        print(f"Fit failed: {e}")
        fit_params = p0

    # Calculate modeled 'actual' radius for all rows
    df['actual_radius'] = radius_model(df['t_days'].values, *fit_params)
    
    return df, fit_params, radius_model

@app.cell
def _(df, pd, np, plt):
    # Assuming "detected radius" corresponds to `revised_saturn_radius`
    # (or could be `saturn_radius`, we'll use revised as it is the final one found)
    df['radius_error_abs'] = (df['revised_saturn_radius'] - df['actual_radius']).abs()
    
    # We smooth over ten frames, forward and backwards in time (so e.g. center=True, window=10 or 11)
    # Using window=21 (10 prior, current, 10 future) or window=11 (5 prior, 5 future).
    # "smoothed over ten frames... forward and backwards in time". Let's use window=21.
    window_size = 21 
    
    # Smoothed absolute error
    smoothed_error = df['radius_error_abs'].rolling(window=window_size, center=True, win_type='hamming').mean()
    df['smoothed_radius_error'] = smoothed_error

    # Plot 1: Absolute error between detected and actual radius
    fig1, ax1 = plt.subplots(figsize=(12, 6))
    ax1.plot(df['date'], df['radius_error_abs'], '.', alpha=0.3, label='Absolute Error (Raw)')
    ax1.plot(df['date'], df['smoothed_radius_error'], color='red', linewidth=2, label='Smoothed Error (Hamming Window)')
    ax1.set_title("Absolute Error between Detected and Actual Saturn Radius")
    ax1.set_xlabel("Date")
    ax1.set_ylabel("Absolute Error (pixels)")
    ax1.grid(True, alpha=0.5)
    ax1.legend()
    fig1.tight_layout()
    fig1
    
    return fig1, df, window_size

@app.cell
def _(df, pd, np, plt, window_size):
    # Plot 2: standard deviation of the detected x and y coordinates over the last ten frames
    # "Standard deviation of the detected x and y coordinates over the last ten frames (forward and backwards in time)"
    
    df['std_x'] = df['revised_saturn_center_x'].rolling(window=window_size, center=True).std()
    df['std_y'] = df['revised_saturn_center_y'].rolling(window=window_size, center=True).std()
    
    # Also calculate standard deviation of raw saturn_center_x/y
    df['std_x_raw'] = df['saturn_center_x'].rolling(window=window_size, center=True).std()
    df['std_y_raw'] = df['saturn_center_y'].rolling(window=window_size, center=True).std()
    
    # Also calculate standard deviation of temporal centers
    df['std_x_temp'] = df['temporal_center_x'].rolling(window=window_size, center=True).std()
    df['std_y_temp'] = df['temporal_center_y'].rolling(window=window_size, center=True).std()

    fig2, ax2 = plt.subplots(3, 1, figsize=(12, 12), sharex=True)
    
    # Raw Hough Transform centers
    ax2[0].plot(df['date'], df['std_x_raw'], label='Std Dev X (Raw Hough)')
    ax2[0].plot(df['date'], df['std_y_raw'], label='Std Dev Y (Raw Hough)')
    ax2[0].set_title("Standard Deviation of Raw Saturn Centers")
    ax2[0].set_ylabel("Std Dev (pixels)")
    ax2[0].grid(True, alpha=0.5)
    ax2[0].legend()
    
    # Revised Centering
    ax2[1].plot(df['date'], df['std_x'], label='Std Dev X (Revised Hough)')
    ax2[1].plot(df['date'], df['std_y'], label='Std Dev Y (Revised Hough)')
    ax2[1].set_title("Standard Deviation of Revised Saturn Centers")
    ax2[1].set_ylabel("Std Dev (pixels)")
    ax2[1].grid(True, alpha=0.5)
    ax2[1].legend()

    # Temporal Centering
    ax2[2].plot(df['date'], df['std_x_temp'], label='Std Dev X (Temporal)')
    ax2[2].plot(df['date'], df['std_y_temp'], label='Std Dev Y (Temporal)')
    ax2[2].set_title("Standard Deviation of Temporal Stabilization Centers")
    ax2[2].set_xlabel("Date")
    ax2[2].set_ylabel("Std Dev (pixels)")
    ax2[2].grid(True, alpha=0.5)
    ax2[2].legend()
    
    fig2.tight_layout()
    fig2
    
    return fig2,

if __name__ == "__main__":
    app.run()
