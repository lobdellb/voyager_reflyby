"""Diagnostic notebook: center of gravity."""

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
    rows = conn.execute(
        """
        SELECT c.*, m.image_time
        FROM image_cog c
        JOIN image_metadata m USING (product_id)
        ORDER BY m.image_time
        """
    ).fetchall()
    mo.md(f"# CoG diagnostics\n\n**{len(rows)}** image_cog rows.")
    return conn, db, mo, plt, rows


@app.cell
def _(mo, plt, rows):
    if not rows:
        mo.md("_No CoG rows._")
    else:
        fig, ax = plt.subplots(figsize=(6, 6))
        sc = ax.scatter(
            [r["cog_col"] for r in rows],
            [r["cog_row"] for r in rows],
            c=range(len(rows)),
            s=10,
            cmap="viridis",
        )
        ax.set_xlabel("cog_col")
        ax.set_ylabel("cog_row")
        ax.set_title("CoG positions (color ~ time order)")
        ax.set_aspect("equal")
        fig.colorbar(sc, ax=ax, label="index")
        mo.mpl.interactive(fig)

        t = [r["image_time"] for r in rows]
        fig2, axes = plt.subplots(2, 2, figsize=(12, 6))
        axes[0, 0].plot(t, [r["cog_row"] for r in rows], lw=0.5)
        axes[0, 0].set_title("cog_row")
        axes[0, 1].plot(t, [r["cog_col"] for r in rows], lw=0.5)
        axes[0, 1].set_title("cog_col")
        axes[1, 0].plot(t, [r["cog_spread_px"] for r in rows], lw=0.5)
        axes[1, 0].set_title("cog_spread_px")
        axes[1, 1].plot(t, [r["cog_edge_dist_px"] for r in rows], lw=0.5)
        axes[1, 1].set_title("cog_edge_dist_px")
        fig2.tight_layout()
        mo.mpl.interactive(fig2)
    return


@app.cell
def _(conn):
    conn.close()
    return


if __name__ == "__main__":
    app.run()
