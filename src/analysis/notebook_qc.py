"""Diagnostic notebook: QC stage."""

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
    rows = conn.execute("SELECT * FROM image_metadata").fetchall()
    mo.md(f"# QC diagnostics\n\n**{len(rows)}** metadata rows.")
    return conn, db, mo, plt, rows


@app.cell
def _(mo, rows):
    reasons = {
        "hand_flagged": sum(1 for r in rows if r["is_hand_flagged_bad"] == 1),
        "not_saturn": sum(1 for r in rows if r["is_saturn_target"] == 0),
        "no_time": sum(1 for r in rows if r["has_image_time"] == 0),
        "bad_shape": sum(1 for r in rows if r["is_expected_shape"] == 0),
        "used": sum(1 for r in rows if r["is_used"] == 1),
        "unused": sum(1 for r in rows if r["is_used"] == 0),
    }
    multi = sum(
        1
        for r in rows
        if sum(
            [
                r["is_hand_flagged_bad"] == 1,
                r["is_saturn_target"] == 0,
                r["has_image_time"] == 0,
                r["is_expected_shape"] == 0,
            ]
        )
        > 1
    )
    reasons["multi_reason"] = multi
    mo.md("## Exclusion reasons\n\n" + "\n".join(f"- **{k}**: {v}" for k, v in reasons.items()))
    return multi, reasons


@app.cell
def _(mo, plt, rows):
    from collections import defaultdict
    from datetime import datetime

    by_day = defaultdict(lambda: {"used": 0, "unused": 0})
    for r in rows:
        t = r["image_time"]
        if t is None or not isinstance(t, datetime):
            continue
        key = t.date().isoformat()
        if r["is_used"] == 1:
            by_day[key]["used"] += 1
        else:
            by_day[key]["unused"] += 1
    if by_day:
        xs = sorted(by_day)
        used = [by_day[x]["used"] for x in xs]
        unused = [by_day[x]["unused"] for x in xs]
        fig, ax = plt.subplots(figsize=(12, 3))
        ax.bar(xs, used, label="used")
        ax.bar(xs, unused, bottom=used, label="unused")
        ax.legend()
        ax.tick_params(axis="x", rotation=45)
        fig.tight_layout()
        mo.mpl.interactive(fig)
    else:
        mo.md("_No dated rows._")
    return by_day, datetime, defaultdict


@app.cell
def _(conn):
    conn.close()
    return


if __name__ == "__main__":
    app.run()
