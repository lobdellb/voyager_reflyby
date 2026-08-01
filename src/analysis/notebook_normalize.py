"""Diagnostic notebook: histogram normalizer."""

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
    rows = conn.execute(
        """
        SELECT h.product_id, h.p01, h.p99, m.image_time
        FROM histogram_norm h
        JOIN image_metadata m USING (product_id)
        ORDER BY m.image_time
        """
    ).fetchall()
    mo.md(f"# Normalize diagnostics\n\n**{len(rows)}** histogram_norm rows.")
    return conn, db, mo, np, plt, rows


@app.cell
def _(mo, plt, rows):
    if not rows:
        mo.md("_No normalize rows._")
    else:
        t = [r["image_time"] for r in rows]
        p99 = [r["p99"] for r in rows]
        span = [r["p99"] - r["p01"] for r in rows]
        fig, axes = plt.subplots(2, 1, figsize=(10, 6), sharex=True)
        axes[0].scatter(t, p99, s=8)
        axes[0].set_ylabel("p99")
        axes[1].scatter(t, span, s=8)
        axes[1].set_ylabel("p99 - p01")
        fig.tight_layout()
        mo.mpl.interactive(fig)
    return


@app.cell
def _(conn):
    conn.close()
    return


if __name__ == "__main__":
    app.run()
