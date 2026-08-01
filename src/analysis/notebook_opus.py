"""Diagnostic notebook: OPUS geometry.

OPUS field map (see stages/opus.py):
  phase_angle_deg <- phase1
  sub_spacecraft_latitude_deg <- sub_observer_planetographic_latitude1
  sub_spacecraft_longitude_deg <- sub_observer_iau_longitude1
  ring_intercept_distance_km <- ring_center_distance
"""

import marimo

__generated_with = "0.9.0"
app = marimo.App()


@app.cell
def _():
    import marimo as mo
    import matplotlib.pyplot as plt

    from voyager_flyby import db

    conn = db.connect()
    db.ensure_schema(conn)
    rows = conn.execute("SELECT * FROM opus_geometry").fetchall()
    meta_n = conn.execute("SELECT COUNT(*) AS n FROM image_metadata").fetchone()["n"]
    mo.md(
        f"# OPUS diagnostics\n\n"
        f"**{len(rows)}** opus_geometry rows / **{meta_n}** image_metadata rows."
    )
    return conn, db, meta_n, mo, plt, rows


@app.cell
def _(mo, rows):
    if rows:
        r = rows[0]
        mo.md(
            "## Example row\n\n"
            + "\n".join(f"- `{k}`: {r[k]}" for k in r.keys() if k != "opus_json")
        )
    else:
        mo.md("_No opus_geometry rows yet._")
    return


@app.cell
def _(mo, plt, rows):
    if not rows:
        mo.md("_No distributions to plot._")
    else:
        fig, axes = plt.subplots(1, 3, figsize=(12, 3))
        for ax, col in zip(
            axes,
            [
                "phase_angle_deg",
                "sub_spacecraft_latitude_deg",
                "ring_intercept_distance_km",
            ],
            strict=True,
        ):
            vals = [r[col] for r in rows if r[col] is not None]
            ax.hist(vals, bins=30)
            ax.set_title(col)
        fig.tight_layout()
        mo.mpl.interactive(fig)
    return


@app.cell
def _(conn):
    conn.close()
    return


if __name__ == "__main__":
    app.run()
