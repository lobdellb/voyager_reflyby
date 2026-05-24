import sqlite3
import argparse
from pathlib import Path
from datetime import datetime, timedelta
import matplotlib.pyplot as plt
import numpy as np
from scipy.optimize import curve_fit

def radius_model(t, A, t0, B, C):
    return A / np.sqrt((t - t0)**2 + B) + C

def main():
    parser = argparse.ArgumentParser(description="Plot Saturn radius vs time from narrow angle camera images.")
    parser.add_argument("--db", type=str, default="data/cache/voyager_cache.sqlite", help="Path to sqlite db")
    parser.add_argument("--output", type=str, default="radius_vs_time.png", help="Output plot filename")
    args = parser.parse_args()

    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Database not found at {db_path}")
        return

    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    query = """
        SELECT m.start_time, a.saturn_radius 
        FROM image_metadata m
        LEFT JOIN image_analysis a USING(img_member)
        WHERE m.is_target = 1 
          AND m.instrument_name NOT LIKE '%WIDE ANGLE%' 
          AND a.saturn_radius IS NOT NULL
        ORDER BY m.start_time ASC
    """
    
    cursor.execute(query)
    rows = cursor.fetchall()
    conn.close()

    if not rows:
        print("No valid records found for narrow angle camera images with a detected radius.")
        return

    dates = []
    radii = []

    for start_time_str, radius in rows:
        try:
            # Handle possible trailing Z or timezone offsets
            if start_time_str.endswith('Z'):
                start_time_str = start_time_str[:-1] + '+00:00'
            dt = datetime.fromisoformat(start_time_str)
            dates.append(dt)
            radii.append(radius)
        except ValueError as e:
            print(f"Error parsing date {start_time_str}: {e}")
            continue

    if not dates:
        print("No dates could be parsed.")
        return

    t_days = np.array([(d - dates[0]).total_seconds() / 86400.0 for d in dates])
    r_obs = np.array(radii)

    from datetime import timezone
    dt1 = datetime(1980, 8, 15, tzinfo=timezone.utc)
    dt2 = datetime(1980, 10, 23, tzinfo=timezone.utc)
    r1, r2 = 100, 600
    slope = (r2 - r1) / ((dt2 - dt1).total_seconds() / 86400.0)

    dt_exc_start = datetime(1980, 11, 3, tzinfo=timezone.utc)
    dt_exc_end = datetime(1980, 11, 23, tzinfo=timezone.utc)

    fit_mask = []
    for d, r in zip(dates, radii):
        line_r = r1 + slope * ((d - dt1).total_seconds() / 86400.0)
        # We only want points that are NOT 'above' the line
        valid = (r <= line_r)
        
        # Exclude points between 1980-11-03 and 1980-11-23
        if d > dt_exc_start and d < dt_exc_end:
            valid = False
            
        fit_mask.append(valid)
    
    fit_mask = np.array(fit_mask)
    t_days_fit = t_days[fit_mask]
    r_obs_fit = r_obs[fit_mask]

    # crude initial guesses
    A0 = 1000
    if len(r_obs_fit) > 0:
        t00 = t_days_fit[np.argmax(r_obs_fit)]
        B0 = 1.0
        C0 = np.percentile(r_obs_fit, 5)
    else:
        t00, B0, C0 = 0, 1.0, 0

    p0 = [A0, t00, B0, C0]

    try:
        params, cov = curve_fit(
            radius_model,
            t_days_fit,
            r_obs_fit,
            p0=p0,
            bounds=([0, t_days_fit.min() if len(t_days_fit) else 0, 1e-6, -np.inf],
                    [np.inf, t_days_fit.max() if len(t_days_fit) else 1, np.inf, np.inf])
        )

        t_fit = np.linspace(t_days.min(), t_days.max(), 1000)
        r_fit = radius_model(t_fit, *params)
        dates_fit = [dates[0] + timedelta(days=t) for t in t_fit]
        fit_success = True
        
        # Print function and params to stdout
        print("Fitted Model: R(t) = A / sqrt((t - t0)^2 + B) + C")
        print(f"Parameters:\n  A  = {params[0]:.2f}\n  t0 = {params[1]:.2f} (days since {dates[0].strftime('%Y-%m-%d')})\n  B  = {params[2]:.2f}\n  C  = {params[3]:.2f}")
    except Exception as e:
        print(f"Curve fit failed: {e}")
        fit_success = False

    plt.figure(figsize=(10, 6))
    
    # Plot filtered points and excluded points in different colors for clarity
    plt.scatter(np.array(dates)[fit_mask], r_obs[fit_mask], s=2, alpha=0.5, color='blue', label='Observed (Fitted)')
    plt.scatter(np.array(dates)[~fit_mask], r_obs[~fit_mask], s=2, alpha=0.5, color='gray', label='Observed (Excluded)')
    
    if fit_success:
        plt.plot(dates_fit, r_fit, color='red', linewidth=2, label='Fit')
        func_str = "R(t) = A / sqrt((t - t0$^2$) + B) + C"
        param_str = f"A= {params[0]:.2f}\nt0= {params[1]:.2f} days\nB= {params[2]:.2f}\nC= {params[3]:.2f}"
        plt.text(0.02, 0.95, f"{func_str}\n{param_str}", transform=plt.gca().transAxes, fontsize=10,
                 verticalalignment='top', bbox=dict(boxstyle='round', facecolor='white', alpha=0.8))
        
    plt.title("Saturn Radius vs. Date (Narrow Angle Camera)")
    plt.xlabel("Date")
    plt.ylabel("Detected Radius (pixels)")
    plt.legend()
    plt.grid(True)
    plt.tight_layout()
    
    plt.savefig(args.output)
    print(f"Plot saved to {args.output}")

if __name__ == "__main__":
    main()
