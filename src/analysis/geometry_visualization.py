import marimo

__generated_with = "0.23.8"
app = marimo.App(width="full")


@app.cell
def _():
    import sqlite3
    import pandas as pd
    import numpy as np
    import matplotlib.pyplot as plt
    import marimo as mo
    from pathlib import Path
    
    return Path, mo, np, pd, plt, sqlite3


@app.cell
def _(Path, pd, sqlite3):
    try:
        _root = Path(__file__).resolve().parent.parent.parent
    except NameError:
        _root = Path.cwd().parent.parent if Path.cwd().name == "analysis" else Path.cwd()

    db_path = _root / "data" / "voyager_cache.___sqlite"
    
    if not db_path.exists():
        df = pd.DataFrame()
        db_error = f"Database not found at {db_path}. Please run geometry getter first."
    else:
        db_error = None
        conn = sqlite3.connect(str(db_path))
        query = '''
            SELECT 
                observation_time_utc,
                phase_angle_deg,
                incidence_angle_deg,
                emission_angle_deg,
                spacecraft_distance_km,
                spacecraft_saturn_radius_rs,
                spacecraft_saturn_longitude_deg,
                spacecraft_saturn_latitude_deg,
                solar_ring_opening_angle_deg,
                observer_ring_opening_angle_deg
            FROM image_geometry
            ORDER BY observation_time_utc
        '''
        df = pd.read_sql(query, conn)
        conn.close()
        
        df['observation_time_utc'] = pd.to_datetime(df['observation_time_utc'])
        df = df.dropna(subset=['observation_time_utc'])
    
    return db_error, df


@app.cell
def _(db_error, mo):
    if db_error:
        header = mo.md(f"### ❌ Error\n{db_error}")
    else:
        header = mo.md("# 🪐 Voyager 1 Saturn Geometry Visualization")
    return (header,)


@app.cell
def _(df, mo):
    if df.empty:
        stat_cards = mo.md("No data loaded.")
    else:
        stat_cards = mo.hstack([
            mo.stat(value=str(len(df)), label="Total Images with Geometry"),
            mo.stat(value=f"{df['spacecraft_saturn_radius_rs'].min():.1f} R_s", label="Min Distance"),
            mo.stat(value=f"{df['spacecraft_saturn_radius_rs'].max():.1f} R_s", label="Max Distance"),
        ], justify="start")
    return (stat_cards,)


@app.cell
def _(df, mo, plt):
    if df.empty:
        dist_plot = mo.md("")
    else:
        fig1 = plt.figure(figsize=(12, 6))
        plt.plot(df['observation_time_utc'], df['spacecraft_saturn_radius_rs'], '.', markersize=2, color='darkblue')
        plt.title('Voyager 1 Distance to Saturn (Saturn Radii)')
        plt.xlabel('Date')
        plt.ylabel('Distance ($R_S$)')
        plt.grid(True, alpha=0.3)
        plt.tight_layout()
        dist_plot = mo.as_html(fig1)
        plt.close()
    return (dist_plot,)


@app.cell
def _(df, mo, plt):
    if df.empty:
        angle_plot = mo.md("")
    else:
        fig2 = plt.figure(figsize=(12, 6))
        valid_phase = df.dropna(subset=['phase_angle_deg'])
        plt.plot(valid_phase['observation_time_utc'], valid_phase['phase_angle_deg'], '.', markersize=2, label='Phase Angle', color='firebrick')
        plt.title('Observation Angles at Saturn')
        plt.xlabel('Date')
        plt.ylabel('Angle (degrees)')
        plt.legend()
        plt.grid(True, alpha=0.3)
        plt.tight_layout()
        angle_plot = mo.as_html(fig2)
        plt.close()
    return (angle_plot,)


@app.cell
def _(df, mo, plt):
    if df.empty:
        ring_plot = mo.md("")
    else:
        fig3 = plt.figure(figsize=(12, 6))
        valid_angles = df.dropna(subset=['observer_ring_opening_angle_deg', 'solar_ring_opening_angle_deg'])
        plt.plot(valid_angles['observation_time_utc'], valid_angles['observer_ring_opening_angle_deg'], '.', markersize=2, label='Observer Ring Opening Angle')
        plt.plot(valid_angles['observation_time_utc'], valid_angles['solar_ring_opening_angle_deg'], '.', markersize=2, label='Solar Ring Opening Angle')
        plt.title('Ring Opening Angles')
        plt.xlabel('Date')
        plt.ylabel('Angle (degrees)')
        plt.legend()
        plt.grid(True, alpha=0.3)
        plt.tight_layout()
        ring_plot = mo.as_html(fig3)
        plt.close()
    return (ring_plot,)


@app.cell
def _(df, mo, plt):
    if df.empty:
        latlon_plot = mo.md("")
    else:
        fig4, (ax1, ax2) = plt.subplots(2, 1, figsize=(12, 10), sharex=True)
        ax1.plot(df['observation_time_utc'], df['spacecraft_saturn_latitude_deg'], '.', markersize=2, color='orange')
        ax1.set_title('Sub-Spacecraft Latitude')
        ax1.set_ylabel('Latitude (degrees)')
        ax1.grid(True, alpha=0.3)

        ax2.plot(df['observation_time_utc'], df['spacecraft_saturn_longitude_deg'], '.', markersize=2, color='purple')
        ax2.set_title('Sub-Spacecraft Longitude')
        ax2.set_ylabel('Longitude (degrees)')
        ax2.set_xlabel('Date')
        ax2.grid(True, alpha=0.3)

        plt.tight_layout()
        latlon_plot = mo.as_html(fig4)
        plt.close()
    return (latlon_plot,)


@app.cell
def _(header, mo, stat_cards):
    mo.vstack([
        header,
        mo.md("---"),
        mo.md("### 📊 Overview"),
        stat_cards
    ])
    return


@app.cell
def _(dist_plot, mo):
    mo.vstack([
        mo.md("---"),
        mo.md("### 🚀 Spacecraft Distance"),
        dist_plot
    ])
    return


@app.cell
def _(angle_plot, mo):
    mo.vstack([
        mo.md("---"),
        mo.md("### 📐 Observation Phase Angle"),
        angle_plot
    ])
    return


@app.cell
def _(mo, ring_plot):
    mo.vstack([
        mo.md("---"),
        mo.md("### 🪐 Ring Opening Angles"),
        ring_plot
    ])
    return


@app.cell
def _(latlon_plot, mo):
    mo.vstack([
        mo.md("---"),
        mo.md("### 🗺️ Sub-Spacecraft Latitude & Longitude"),
        latlon_plot
    ])
    return


if __name__ == "__main__":
    app.run()
