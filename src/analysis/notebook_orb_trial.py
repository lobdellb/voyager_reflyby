import marimo

__generated_with = "0.24.0"
app = marimo.App(width="full")


@app.cell
def _():
    import sqlite3

    import cv2
    import marimo as mo
    import pandas as pd
    import plotly.express as px

    from orb_trial import config
    from orb_trial import frames as fr
    from orb_trial import inspect_pair as inspect

    conn = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    summary_path = config.REPORT_DIR / "summary.md"
    mo.md(
        summary_path.read_text()
        if summary_path.exists()
        else f"No report yet: `inv {config.TAG}-trial`."
    )
    return conn, cv2, fr, inspect, mo, pd, px


@app.cell
def _(conn, pd):
    frames_df = pd.read_sql_query("SELECT * FROM frames ORDER BY idx", conn)
    solutions = pd.read_sql_query(
        "SELECT * FROM solutions WHERE variant IN ('no_pins', 'all_pins')", conn
    )
    links = pd.read_sql_query(
        "SELECT l.*, r.used, r.why_unused, r.robust_weight, r.residual_px FROM links l "
        "LEFT JOIN link_results r ON l.i = r.i AND l.j = r.j AND r.variant = 'all_pins'",
        conn,
    )
    pins = pd.read_sql_query("SELECT * FROM pin_eval", conn)
    queue = pd.read_sql_query(
        "SELECT * FROM review_queue WHERE variant = 'all_pins' ORDER BY rank", conn
    )
    return frames_df, links, pins, queue, solutions


@app.cell
def _(mo):
    mo.md("""
    ## Coverage and link quality over the film
    """)
    return


@app.cell
def _(px, solutions):
    px.scatter(
        solutions[solutions["variant"] == "all_pins"],
        x="idx",
        y="n_good_links",
        color="n_rejected_links",
        title="Accepted links per frame, coloured by rejected links",
    )
    return


@app.cell
def _(links, px):
    with_shift = links[links["n_inliers"] > 0]
    px.histogram(with_shift, x="n_inliers", color="offset_frames", log_x=True, nbins=80)
    return


@app.cell
def _(mo):
    mo.md("""
    ## Pins: register against the solve with the pin held out
    """)
    return


@app.cell
def _(pins, px):
    px.scatter(
        pins,
        x="err_register",
        y="err_orb_held_out",
        hover_data=["idx", "queue_rank_pct_held_out"],
        log_x=True,
        log_y=True,
    )
    return


@app.cell
def _(mo, pins):
    mo.ui.table(pins.sort_values("err_orb_held_out", ascending=False))
    return


@app.cell
def _(mo):
    mo.md("""
    ## Review queue, worst first
    """)
    return


@app.cell
def _(frames_df, mo, queue, solutions):
    all_pins = solutions[solutions["variant"] == "all_pins"]
    columns = ["idx", "n_links", "n_good_links", "n_rejected_links", "max_residual_px"]
    review = queue.merge(all_pins[columns], on="idx").merge(
        frames_df[["idx", "product_id", "image_time", "camera", "filter_name", "zoom"]], on="idx"
    )
    mo.ui.table(review.head(500))
    return


@app.cell
def _(mo):
    frame_i = mo.ui.number(start=0, value=1000, label="frame i")
    offset = mo.ui.dropdown(["1", "2", "3", "5", "8"], value="1", label="offset")
    mo.hstack([frame_i, offset])
    return frame_i, offset


@app.cell
def _(conn, cv2, fr, frame_i, inspect, mo, offset):
    # Green: inliers. Red: matches outside the winning group. Lower row: the two frames
    # overlaid in red and cyan under each placement; colour fringes mean misalignment.
    frames_list = fr.load_frames()
    picture = inspect.draw(
        int(frame_i.value), int(frame_i.value) + int(offset.value), conn, frames_list
    )
    ok, png = cv2.imencode(".png", picture)
    mo.image(png.tobytes() if ok else None)
    return


if __name__ == "__main__":
    app.run()
