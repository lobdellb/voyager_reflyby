"""Diagnostic notebook: ingest stage."""

import marimo

__generated_with = "0.9.0"
app = marimo.App()


@app.cell
def _():
    import json
    from collections import Counter

    import marimo as mo
    import matplotlib.pyplot as plt
    import numpy as np

    from voyager_flyby import config, db

    conn = db.connect()
    db.ensure_schema(conn)
    rows = conn.execute("SELECT * FROM image_metadata").fetchall()
    mo.md(f"# Ingest diagnostics\n\n**{len(rows)}** products in `image_metadata`.")
    return Counter, config, conn, db, json, mo, np, plt, rows


@app.cell
def _(Counter, mo, plt, rows):
    targets = Counter(r["target_name"] or "(NULL)" for r in rows)
    filters = Counter(r["filter_name"] or "(NULL)" for r in rows)
    instruments = Counter(r["instrument_name"] or "(NULL)" for r in rows)

    fig, axes = plt.subplots(1, 3, figsize=(14, 4))
    for ax, data, title in zip(
        axes,
        [targets, filters, instruments],
        ["target_name", "filter_name", "instrument_name"],
        strict=True,
    ):
        labels = list(data.keys())[:20]
        vals = [data[k] for k in labels]
        ax.barh(labels, vals)
        ax.set_title(title)
    fig.tight_layout()
    mo.mpl.interactive(fig)
    return axes, fig, filters, instruments, targets


@app.cell
def _(mo, rows):
    cols = [
        "product_id",
        "image_id",
        "target_name",
        "instrument_name",
        "filter_name",
        "image_time",
        "exposure_duration",
        "image_lines",
        "image_line_samples",
    ]
    null_counts = {
        c: sum(1 for r in rows if r[c] is None) for c in cols if rows and c in rows[0].keys()
    }
    mo.md("## NULL counts\n\n" + "\n".join(f"- `{k}`: {v}" for k, v in null_counts.items()))
    return cols, null_counts


@app.cell
def _(Counter, json, mo, rows):
    shapes = Counter((r["image_lines"], r["image_line_samples"]) for r in rows)
    off = [
        r
        for r in rows
        if (r["image_lines"], r["image_line_samples"]) != (1000, 1000)
        and r["image_lines"] is not None
    ]
    lines = [f"- shape counts: {dict(shapes)}"]
    for r in off[:20]:
        pvl = {}
        try:
            pvl = json.loads(r["pvl_json"] or "{}")
        except Exception:
            pass
        lines.append(
            f"- `{r['product_id']}` data=({r['image_lines']},{r['image_line_samples']}) "
            f"label LINES={pvl.get('LINES')} LINE_SAMPLES={pvl.get('LINE_SAMPLES')}"
        )
    mo.md("## Shapes\n\n" + "\n".join(lines))
    return lines, off, shapes


@app.cell
def _(Counter, mo, plt, rows):
    from datetime import datetime

    days = Counter()
    for r in rows:
        t = r["image_time"]
        if t is None:
            continue
        if isinstance(t, datetime):
            days[t.date().isoformat()] += 1
    if days:
        xs = sorted(days)
        ys = [days[x] for x in xs]
        fig2, ax2 = plt.subplots(figsize=(12, 3))
        ax2.plot(xs, ys, marker=".")
        ax2.set_title("images per day")
        ax2.tick_params(axis="x", rotation=45)
        fig2.tight_layout()
        mo.mpl.interactive(fig2)
    else:
        mo.md("_No image_time values to plot._")
    return days, datetime


@app.cell
def _(conn):
    conn.close()
    return


if __name__ == "__main__":
    app.run()
