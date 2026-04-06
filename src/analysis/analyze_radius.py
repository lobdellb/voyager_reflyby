import sqlite3
import argparse
from pathlib import Path
from datetime import datetime
import matplotlib.pyplot as plt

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
        SELECT start_time, saturn_radius 
        FROM processed_images 
        WHERE is_target = 1 
          AND instrument_name NOT LIKE '%WIDE ANGLE%' 
          AND saturn_radius IS NOT NULL
        ORDER BY start_time ASC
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

    plt.figure(figsize=(10, 6))
    plt.scatter(dates, radii, s=2, alpha=0.5, color='blue')
    plt.title("Saturn Radius vs. Date (Narrow Angle Camera)")
    plt.xlabel("Date")
    plt.ylabel("Detected Radius (pixels)")
    plt.grid(True)
    plt.tight_layout()
    
    plt.savefig(args.output)
    print(f"Plot saved to {args.output}")

if __name__ == "__main__":
    main()
