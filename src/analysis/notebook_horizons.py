"""Diagnostic notebook: Horizons trajectory."""

import marimo

__generated_with = "0.9.0"
app = marimo.App()


@app.cell
def _():
    import marimo as mo
    import matplotlib.pyplot as plt
    import numpy as np

    from voyager_flyby import db

    conn = db.connect()
    db.ensure_schema(conn)
    rows = conn.execute("SELECT * FROM horizons_state ORDER BY time").fetchall()
    times = conn.execute(
        "SELECT image_time FROM image_metadata WHERE image_time IS NOT NULL"
    ).fetchall()
    mo.md(f"# Horizons diagnostics\n\n**{len(rows)}** state vectors.")
    return conn, db, mo, np, plt, rows, times


@app.cell
def _(mo, np, plt, rows):
    if len(rows) < 2:
        mo.md("_Not enough Horizons rows._")
    else:
        x = np.array([r["x_km"] for r in rows])
        y = np.array([r["y_km"] for r in rows])
        z = np.array([r["z_km"] for r in rows])
        fig = plt.figure(figsize=(8, 6))
        ax = fig.add_subplot(111, projection="3d")
        ax.plot(x, y, z, lw=0.5)
        ax.set_title("Voyager 1 relative to Saturn barycenter (km)")
        mo.mpl.interactive(fig)

        dist = np.sqrt(x**2 + y**2 + z**2)
        t = [r["time"] for r in rows]
        fig2, ax2 = plt.subplots(figsize=(10, 3))
        ax2.semilogy(t, dist)
        ax2.set_title("distance to Saturn (km)")
        fig2.tight_layout()
        mo.mpl.interactive(fig2)

        vx = np.array([r["vx_km_s"] for r in rows])
        vy = np.array([r["vy_km_s"] for r in rows])
        vz = np.array([r["vz_km_s"] for r in rows])
        speed = np.sqrt(vx**2 + vy**2 + vz**2)
        fig3, ax3 = plt.subplots(figsize=(10, 3))
        ax3.plot(t, speed)
        ax3.set_title("relative speed (km/s)")
        fig3.tight_layout()
        mo.mpl.interactive(fig3)
    return


@app.cell
def _(conn):
    conn.close()
    return


if __name__ == "__main__":
    app.run()
