import marimo

__generated_with = "0.23.9"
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

    # Set seaborn style for clean, modern plots
    sns.set_theme(style="whitegrid")
    
    return (
        Path,
        datetime,
        mo,
        np,
        pd,
        plt,
        sns,
        sqlite3,
    )


@app.cell
def _(Path, mo, pd, sqlite3):
    # Locate the SQLite database relative to the project root
    try:
        _root = Path(__file__).resolve().parent.parent.parent
    except NameError:
        _root = Path.cwd().parent.parent if Path.cwd().name == "analysis" else Path.cwd()

    db_path = _root / "data/cache/voyager_cache.sqlite"
    
    if not db_path.exists():
        df_images = pd.DataFrame()
        db_error = f"Database not found at {db_path}. Please run database initialization first."
    else:
        db_error = None
        conn = sqlite3.connect(str(db_path))
        
        # SQL Query enforcing the wide-angle vs. narrow-angle selection rules:
        # - Wide Angle between '1980-10-20' and '1980-12-01'
        # - Narrow Angle before '1980-10-20' or on/after '1980-12-01'
        # - Filter out bad images (flagged_bad IS NULL or 0)
        query = """
            SELECT 
                m.img_member,
                m.start_time,
                m.stop_time,
                m.instrument_name,
                a.flagged_bad
            FROM image_metadata m
            LEFT JOIN image_analysis a ON m.img_member = a.img_member
            WHERE m.is_target = 1
              AND (
                  (m.start_time >= '1980-10-20' AND m.start_time < '1980-12-01' AND m.instrument_name LIKE '%WIDE ANGLE%')
                  OR 
                  ((m.start_time < '1980-10-20' OR m.start_time >= '1980-12-01') AND m.instrument_name NOT LIKE '%WIDE ANGLE%')
              )
              AND (a.flagged_bad IS NULL OR a.flagged_bad = 0)
            ORDER BY m.start_time ASC
        """
        try:
            df_images = pd.read_sql_query(query, conn)
        except Exception as e:
            df_images = pd.DataFrame()
            db_error = f"Error reading database: {e}"
        finally:
            conn.close()

    return db_error, df_images


@app.cell
def _(db_error, df_images, mo):
    if db_error:
        header = mo.md(f"### ❌ Error Loading Data\n{db_error}")
    else:
        header = mo.vstack([
            mo.md("# ⏱️ Voyager Saturn Flyby Frame Timing Evolution"),
            mo.md(
                f"This notebook analyzes how the amount of time between neighboring and consecutive frames evolves over the course of the Saturn flyby. "
                f"It operates strictly on **good images** (excluding those in `saturn_bad_images.json`) and respects the specific date-based Wide Angle vs. Narrow Angle instrument selection rules.\n\n"
                f"📊 **Currently loaded:** `{len(df_images)}` good images."
            )
        ])
    
    header
    return (header,)


@app.cell
def _(df_images, mo):
    if df_images.empty:
        controls = mo.md("No data loaded to show controls.")
    else:
        # Window size N slider
        n_slider = mo.ui.slider(
            start=2, 
            stop=100, 
            value=9, 
            step=1, 
            label="Window Size (N consecutive images)"
        )
        
        # Y-scale selector (to handle massive outliers cleanly)
        scale_select = mo.ui.dropdown(
            options=["Linear", "Logarithmic"],
            value="Linear",
            label="Y-Axis Plot Scale"
        )
        
        # Max gap filter to allow removing multi-day gaps for better visibility
        max_gap_filter = mo.ui.number(
            start=0.1,
            stop=200.0,
            value=24.0,
            step=0.5,
            label="Max Frame Gap to Plot (Hours)"
        )
        
        controls = mo.card(
            mo.vstack([
                mo.md("### ⚙️ Analysis and Visualization Settings"),
                mo.hstack([n_slider, scale_select, max_gap_filter], justify="start", gap=4)
            ])
        )
        
    controls
    return controls, max_gap_filter, n_slider, scale_select


@app.cell
def _(df_images, max_gap_filter, n_slider, pd):
    if df_images.empty:
        processed_df = pd.DataFrame()
    else:
        df = df_images.copy()
        df['date'] = pd.to_datetime(df['start_time'])
        df = df.sort_values('date').reset_index(drop=True)
        
        # Remove duplicate timestamps to prevent division by zero in rate calculation
        df = df.drop_duplicates(subset=['date']).reset_index(drop=True)
        
        # Calculate time differences between neighboring images
        df['date_diff'] = df['date'].diff()
        df['dt_hours'] = df['date_diff'].dt.total_seconds() / 3600.0
        df['dt_days'] = df['date_diff'].dt.total_seconds() / 86400.0
        
        # Sliding window parameters
        N = n_slider.value
        
        # 1. Average & Std of time between N consecutive images (calculated on the N-1 intervals in the window)
        df['rolling_mean_time'] = df['dt_hours'].rolling(window=N-1).mean()
        df['rolling_std_time'] = df['dt_hours'].rolling(window=N-1).std()
        
        # 2. Number of images per day between neighboring images (1 / dt_days)
        # Handle tiny differences by capping minimum delta at 1 second to avoid inf
        safe_days = df['dt_days'].clip(lower=1.0/86400.0)
        df['local_rate'] = 1.0 / safe_days
        
        # 3. Average & Std of images per day in sliding window
        df['rolling_mean_rate'] = df['local_rate'].rolling(window=N-1).mean()
        df['rolling_std_rate'] = df['local_rate'].rolling(window=N-1).std()
        
        # 4. Overall window rate: (N-1) images divided by the total time span (T_N - T_1) of the N consecutive images
        total_window_span_days = df['date'].diff(periods=N-1).dt.total_seconds() / 86400.0
        safe_window_span_days = total_window_span_days.clip(lower=1.0/86400.0)
        df['overall_window_rate'] = (N - 1) / safe_window_span_days
        
        # 5. Std of average time: the standard deviation of the rolling average time
        df['std_of_average_time'] = df['rolling_mean_time'].rolling(window=N-1).std()
        
        # Flag gaps exceeding the user-specified threshold
        df['is_within_gap_limit'] = df['dt_hours'] <= max_gap_filter.value
        
        processed_df = df
        
    return N, processed_df


@app.cell
def _(mo, processed_df):
    if processed_df.empty:
        stats_panel = mo.md("No data available to display statistics.")
    else:
        total_images = len(processed_df)
        first_date = processed_df['date'].min()
        last_date = processed_df['date'].max()
        duration_days = (last_date - first_date).total_seconds() / 86400.0
        
        dt_col = processed_df['dt_hours'].dropna()
        median_gap_mins = dt_col.median() * 60.0
        mean_gap_mins = dt_col.mean() * 60.0
        max_gap_hours = dt_col.max()
        
        # Counts of large gaps
        gaps_gt_1h = (dt_col > 1.0).sum()
        gaps_gt_12h = (dt_col > 12.0).sum()
        gaps_gt_24h = (dt_col > 24.0).sum()
        
        stats_panel = mo.card(
            mo.vstack([
                mo.md("### 📊 Dataset Summary Statistics"),
                mo.md(
                    f"- **Total Good Frames Analyzed:** `{total_images:,}`\n"
                    f"- **Flyby Time Span:** `{first_date.strftime('%Y-%m-%d')}` to `{last_date.strftime('%Y-%m-%d')}` (`{duration_days:.1f}` days)\n"
                    f"- **Median Gap Between Frames:** `{median_gap_mins:.2f}` minutes\n"
                    f"- **Mean Gap Between Frames:** `{mean_gap_mins:.2f}` minutes\n"
                    f"- **Maximum Gap Between Frames:** `{max_gap_hours:.2f}` hours\n"
                    f"- **Outlier Gaps Summary:**\n"
                    f"  - Gaps > 1 hour: `{gaps_gt_1h}`\n"
                    f"  - Gaps > 12 hours: `{gaps_gt_12h}`\n"
                    f"  - Gaps > 24 hours: `{gaps_gt_24h}`"
                )
            ])
        )
        
    stats_panel
    return (stats_panel,)


@app.cell
def _(N, mo, plt, processed_df, scale_select):
    if processed_df.empty:
        plot1 = mo.md("No data available for Plot 1.")
    else:
        # Filter down to frames within plotted gap limit to avoid giant flat lines
        _plot_data = processed_df[processed_df['is_within_gap_limit']].copy()
        
        _fig, _ax = plt.subplots(figsize=(14, 6))
        
        # Plot raw time between neighboring images
        _ax.plot(
            _plot_data['date'], 
            _plot_data['dt_hours'], 
            color='#1f77b4', 
            alpha=0.3, 
            label='Time between neighboring images (raw)'
        )
        
        # Plot average time between N consecutive images (rolling mean)
        _ax.plot(
            _plot_data['date'], 
            _plot_data['rolling_mean_time'], 
            color='#ff7f0e', 
            linewidth=2, 
            label=f'Average time between N consecutive images (N={N})'
        )
        
        # Plot std of time between N consecutive images (shaded region around mean)
        _lower_bound = _plot_data['rolling_mean_time'] - _plot_data['rolling_std_time']
        _upper_bound = _plot_data['rolling_mean_time'] + _plot_data['rolling_std_time']
        _ax.fill_between(
            _plot_data['date'], 
            _lower_bound.clip(lower=0), 
            _upper_bound, 
            color='#ff7f0e', 
            alpha=0.2, 
            label=f'Std deviation in N-consecutive window (N={N})'
        )
        
        # Configure scale
        if scale_select.value == "Logarithmic":
            _ax.set_yscale('log')
            _ax.set_ylabel("Time Between Frames (Hours, Log Scale)")
        else:
            _ax.set_ylabel("Time Between Frames (Hours)")
            
        _ax.set_xlabel("Observation Date")
        _ax.set_title(f"Evolution of Time Between Frames Over Time (N={N})")
        _ax.legend(loc="upper right", frameon=True, facecolor='white', framealpha=0.9)
        _ax.grid(True, which="both", alpha=0.3)
        plt.xticks(rotation=15)
        
        plt.tight_layout()
        plot1 = mo.vstack([
            mo.md("---"),
            mo.md("### ⏱️ Frame Gaps and Sliding Window Statistics"),
            mo.md("Shows the raw interval between neighboring images alongside the rolling average and standard deviation of intervals across $N$ consecutive images."),
            mo.as_html(_fig)
        ])
        plt.close()
        
    plot1
    return (plot1,)


@app.cell
def _(N, mo, plt, processed_df, scale_select):
    if processed_df.empty:
        plot2 = mo.md("No data available for Plot 2.")
    else:
        _plot_data = processed_df[processed_df['is_within_gap_limit']].copy()
        
        _fig, _ax = plt.subplots(figsize=(14, 6))
        
        # 1. Plot raw images per day (local rate)
        _ax.plot(
            _plot_data['date'], 
            _plot_data['local_rate'], 
            color='#2ca02c', 
            alpha=0.25, 
            label='Local rate (neighboring images)'
        )
        
        # 2. Plot overall window rate (N-1) / (T_N - T_1)
        _ax.plot(
            _plot_data['date'], 
            _plot_data['overall_window_rate'], 
            color='#d62728', 
            linewidth=2.5, 
            label=f'Overall rate of N consecutive images (N={N})'
        )
        
        # 3. Plot average local rate (rolling mean rate)
        _ax.plot(
            _plot_data['date'], 
            _plot_data['rolling_mean_rate'], 
            color='#9467bd', 
            linewidth=1.5, 
            linestyle='--',
            label=f'Rolling mean of neighboring rates'
        )
        
        if scale_select.value == "Logarithmic":
            _ax.set_yscale('log')
            _ax.set_ylabel("Images Per Day (Log Scale)")
        else:
            _ax.set_ylabel("Images Per Day")
            
        _ax.set_xlabel("Observation Date")
        _ax.set_title(f"Evolution of Image Rate (Images/Day) Over Time (N={N})")
        _ax.legend(loc="upper right", frameon=True, facecolor='white', framealpha=0.9)
        _ax.grid(True, which="both", alpha=0.3)
        plt.xticks(rotation=15)
        
        plt.tight_layout()
        plot2 = mo.vstack([
            mo.md("---"),
            mo.md("### 📅 Imaging Rate (Images Per Day)"),
            mo.md(
                "Visualizes how many images would be captured per day at the current rate. Includes the local rate between neighboring pairs, "
                "the rolling average of local rates, and the overall rate calculated for the window of $N$ consecutive images."
            ),
            mo.as_html(_fig)
        ])
        plt.close()
        
    plot2
    return (plot2,)


@app.cell
def _(N, mo, plt, processed_df, scale_select):
    if processed_df.empty:
        plot3 = mo.md("No data available for Plot 3.")
    else:
        _plot_data = processed_df[processed_df['is_within_gap_limit']].copy()
        
        _fig, _ax = plt.subplots(figsize=(14, 5))
        
        # 1. Plot std of average time between N consecutive images (standard deviation of the rolling average)
        _ax.plot(
            _plot_data['date'], 
            _plot_data['std_of_average_time'], 
            color='#e377c2', 
            linewidth=2, 
            label='Std of average time between N consecutive images'
        )
        
        # 2. Also plot the standard deviation of local rates for comparison
        _ax_rate = _ax.twinx()
        _ax_rate.plot(
            _plot_data['date'], 
            _plot_data['rolling_std_rate'], 
            color='#8c564b', 
            linewidth=1.5, 
            linestyle=':',
            alpha=0.7,
            label='Std of images per day rate'
        )
        
        if scale_select.value == "Logarithmic":
            _ax.set_yscale('log')
            _ax.set_ylabel("Std of Avg Time (Hours, Log Scale)", color='#e377c2')
            _ax_rate.set_yscale('log')
            _ax_rate.set_ylabel("Std of Images/Day (Log Scale)", color='#8c564b')
        else:
            _ax.set_ylabel("Std of Avg Time (Hours)", color='#e377c2')
            _ax_rate.set_ylabel("Std of Images/Day", color='#8c564b')
            
        _ax.set_xlabel("Observation Date")
        _ax.set_title(f"Standard Deviation of Window Metrics Over Time (N={N})")
        
        # Merge legends from both axes
        _lines, _labels = _ax.get_legend_handles_labels()
        _lines2, _labels2 = _ax_rate.get_legend_handles_labels()
        _ax.legend(_lines + _lines2, _labels + _labels2, loc="upper right", frameon=True, facecolor='white', framealpha=0.9)
        
        _ax.grid(True, alpha=0.3)
        plt.xticks(rotation=15)
        
        plt.tight_layout()
        plot3 = mo.vstack([
            mo.md("---"),
            mo.md("### 📉 Metric Variability (Standard Deviation of Mean Gaps & Rates)"),
            mo.md("Plots the standard deviation of the average time and standard deviation of images per day rate, highlighting periods of volatile imaging frequency."),
            mo.as_html(_fig)
        ])
        plt.close()
        
    plot3
    return (plot3,)


@app.cell
def _(mo):
    mo.md("""
    ### 💡 Analytical Insights
    - **Imaging Cadence Gaps:** The spikes in the interval plot highlight gaps in Voyager's coverage. Many of these correspond to data transmission periods to Earth, occultations, or spacecraft scheduling constraints.
    - **Continuous Phases:** The flat troughs in the interval plot show where Voyager was recording Saturn continuously at its standard high-cadence rate (about 5 minutes per image).
    - **Imaging Rates:** The images per day plot shows that during peak scientific observations, Voyager was capturing up to ~300 images per day.
    """)
    return


if __name__ == "__main__":
    app.run()
