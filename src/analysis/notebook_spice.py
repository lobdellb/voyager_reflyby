import marimo

__generated_with = "0.23.13"
app = marimo.App(width="medium")


@app.cell
def _():
    import json
    import sys

    import marimo as mo
    import numpy as np
    import pandas as pd
    import plotly.express as px
    import plotly.graph_objects as go

    sys.path.insert(0, str(mo.notebook_dir()))
    import notebook_helpers as nh

    from voyager_flyby import config, db
    from voyager_flyby.stages.spice import coverage_summary

    conn = db.connect()
    df = pd.read_sql_query(
        """
        SELECT s.*, m.image_time, m.instrument_name, m.filter_name
        FROM spice_geometry s JOIN image_metadata m USING (product_id)
        ORDER BY m.image_time
        """,
        conn,
        parse_dates=["image_time"],
    )
    mo.md(
        f"# SPICE geometry diagnostics — {len(df)} rows\n\n"
        "```\n" + coverage_summary(conn) + "\n```\n\n"
        "**Read this before trusting the numbers.** Pointing comes from the 1996 "
        "QMW C-kernels, built from the Voyager SEDR with *no* image navigation: it "
        "carries roughly **30 px of absolute error** and ~11 px frame-to-frame "
        "(`KI-5`). It is a strong prior, not truth. Separately, ~3% of frames have "
        "no pointing record at their own shutter close and borrow one from a "
        "neighbouring observation, up to 13 minutes away (`KI-7`) — filter on "
        "`ABS(pointing_dt_s)` to find them."
    )
    return conn, config, df, go, json, mo, nh, np, pd, px


@app.cell
def _(df, mo, np, px):
    _d = df.dropna(subset=["pointing_dt_s"]).copy()
    _d["abs_dt"] = _d.pointing_dt_s.abs().clip(lower=0.01)
    fig_dt = px.histogram(
        _d,
        x="abs_dt",
        log_x=True,
        log_y=True,
        nbins=80,
        title="Pointing staleness |pointing_dt_s| — the spike is frames using their own record",
        labels={"abs_dt": "seconds from image_time to the C-kernel record used"},
    )
    mo.vstack(
        [
            mo.md(
                "## 1. How fresh is the pointing?\n\n"
                f"Median |dt| = **{_d.abs_dt.median():.2f} s**; "
                f"{(_d.abs_dt <= 2).mean() * 100:.1f}% within 2 s. The 2 s floor is PVL "
                "`STOP_TIME` being rounded to whole seconds, not staleness. The tail past "
                "60 s is `KI-7`."
            ),
            fig_dt,
        ]
    )
    return


@app.cell
def _(df, mo, nh, np, px):
    _days = [
        "1980-08-24",
        "1980-09-15",
        "1980-10-15",
        "1980-10-30",
        "1980-11-06",
        "1980-11-10",
        "1980-11-20",
        "1980-12-05",
        "1980-12-15",
    ]
    _picks = []
    for _day in _days:
        _g = df[
            (df.image_time.dt.strftime("%Y-%m-%d") == _day)
            & df.saturn_col.notna()
            & (df.saturn_eq_radius_px < 3000)
        ]
        if len(_g):
            _picks.append(_g.iloc[len(_g) // 2])

    _tiles = [nh.render_overlay(r) for r in _picks]
    _n_cols = 3
    _rows = (len(_tiles) + _n_cols - 1) // _n_cols
    _sheet = np.zeros((_rows * 460, _n_cols * 460, 3), dtype=np.uint8)
    for _i, _t in enumerate(_tiles):
        _r, _c = divmod(_i, _n_cols)
        _sheet[_r * 460 : (_r + 1) * 460, _c * 460 : (_c + 1) * 460] = _t
    fig_overlay = px.imshow(_sheet)
    fig_overlay.update_layout(height=330 * _rows, width=330 * _n_cols)
    fig_overlay.update_xaxes(showticklabels=False)
    fig_overlay.update_yaxes(showticklabels=False)

    mo.vstack(
        [
            mo.md(
                "## 2. Does the predicted geometry land on the actual planet?\n\n"
                "**This is the acceptance test.** Numbers can agree while a sign "
                "convention is flipped; a ring ellipse landing on the actual rings "
                "cannot. Red = predicted limb (an ellipse — Saturn is 10% oblate). "
                "Blue/green/yellow = ring radii "
                "74,500 / 117,580 / 136,775 km projected through the stored C-matrix.\n\n"
                "Expect a visible offset of tens of pixels: that is `KI-5`, not a bug. "
                "What matters is that the *shape, tilt and scale* track the real planet."
            ),
            fig_overlay,
        ]
    )
    return


@app.cell
def _(df, mo, px):
    _d = df.dropna(subset=["saturn_col"])
    fig_centre = px.scatter(
        _d,
        x="image_time",
        y=["saturn_col", "saturn_row"],
        title="Predicted Saturn centre (px). Excursions past 0–999 near closest approach are real",
    )
    fig_centre.add_hrect(y0=0, y1=999, fillcolor="green", opacity=0.06, line_width=0)
    fig_radius = px.scatter(
        _d,
        x="image_time",
        y="saturn_eq_radius_px",
        log_y=True,
        color="instrument_name",
        title="Predicted Saturn equatorial radius (px, log)",
    )
    mo.vstack([mo.md("## 3. Where and how big is Saturn?"), fig_centre, fig_radius])
    return


@app.cell
def _(df, mo, px):
    _d = df.dropna(subset=["ring_opening_deg"])
    fig_ring = px.scatter(
        _d,
        x="image_time",
        y=["ring_opening_deg", "solar_ring_opening_deg"],
        title="Ring opening angle — must cross zero at the Nov 12/13 ring-plane crossing",
    )
    fig_ring.add_hline(y=0, line_dash="dash")
    fig_phase = px.scatter(
        _d,
        x="image_time",
        y="phase_angle_deg",
        title="Phase angle — 14° (approach) → ~137° (closest approach) → 118° (crescent)",
    )
    mo.vstack(
        [
            mo.md(
                "## 4. Physical sanity\n\n"
                "Two independent shape checks. Voyager 1 crossed the ring plane "
                "**twice** around closest approach, so expect two sign changes. Phase "
                "angle rising past 90° is Saturn becoming a crescent as we look back."
            ),
            fig_ring,
            fig_phase,
        ]
    )
    return


@app.cell
def _(conn, mo, np, pd, px):
    df_x = pd.read_sql_query(
        """
        SELECT s.phase_angle_deg AS spice_phase, o.phase_angle_deg AS opus_phase,
               s.ring_opening_deg, m.image_time
        FROM spice_geometry s
        JOIN opus_geometry o USING (product_id)
        JOIN image_metadata m USING (product_id)
        WHERE o.phase_angle_deg IS NOT NULL AND s.phase_angle_deg IS NOT NULL
        """,
        conn,
        parse_dates=["image_time"],
    )
    df_x["residual"] = df_x.spice_phase - df_x.opus_phase
    fig_x = px.scatter(
        df_x,
        x="image_time",
        y="residual",
        title="SPICE minus OPUS phase angle (deg) — acceptance is |residual| within 0.05°",
    )
    mo.vstack(
        [
            mo.md(
                "## 5. Cross-check against OPUS\n\n"
                f"Overlap: **{len(df_x)}** images (OPUS has geometry for only 56% of the "
                "set and none after 1980-11-21 — that gap, `KI-4`, is why we use SPICE).\n\n"
                f"Median residual **{df_x.residual.median():+.5f}°**, "
                f"p90 **{df_x.residual.abs().quantile(0.9):.5f}°**, "
                f"max **{df_x.residual.abs().max():.5f}°**.\n\n"
                "**This validates our arithmetic, not the pointing.** OPUS's VGISS "
                "geometry derives from the same SEDR, so the two share any pointing "
                "error. Independent validation is panel 2 (does it land on the planet?)."
            ),
            fig_x,
        ]
    )
    return


@app.cell
def _(df, mo, np, px):
    _d = df[
        (df.image_time >= "1980-09-10")
        & (df.image_time < "1980-09-20")
        & df.saturn_col.notna()
        & (df.pointing_dt_s.abs() <= 2)
    ].sort_values("image_time")
    _gap = _d.image_time.diff().dt.total_seconds().values[1:]
    _step = np.hypot(_d.saturn_col.diff().values[1:], _d.saturn_row.diff().values[1:])
    _m = _gap < 600
    _centred = _step[_m]
    # baseline: with no centring the frame never moves, so Saturn's own excursion
    # from frame centre IS the apparent jump between frames
    _off = np.hypot(_d.saturn_col - 499.5, _d.saturn_row - 499.5).values
    _raw = np.abs(np.diff(_off))[_m]
    fig_jit = px.histogram(
        {"SPICE-centred residual step": _centred, "no centring": _raw},
        barmode="overlay",
        nbins=60,
        log_y=True,
        title="Frame-to-frame movement (px), consecutive September frames",
    )
    mo.vstack(
        [
            mo.md(
                "## 6. Would centring on this actually steady the video?\n\n"
                f"Over **{_m.sum()}** consecutive frame pairs: median movement "
                f"**{np.median(_raw):.1f} px** uncentred vs **{np.median(_centred):.1f} px** "
                f"using the predicted centre — about "
                f"**{np.median(_raw) / max(np.median(_centred), 1e-9):.1f}×** "
                "less. The residual is small *and* slowly varying, which is what makes a "
                "watchable timelapse; a constant offset is invisible, jitter is not."
            ),
            fig_jit,
        ]
    )
    return


@app.cell
def _(conn, mo, np, pd, px):
    df_sc = pd.read_sql_query(
        """
        SELECT s.regime, s.theta_deg, s.output_scale_deg_px, s.zoom,
               s.displayed_diameter_px, m.image_time, m.instrument_name
        FROM saturn_centered_scaled s JOIN image_metadata m USING (product_id)
        WHERE (s.regime IN ('A','D') AND m.instrument_name LIKE '%NARROW%')
           OR (s.regime IN ('B','C') AND m.instrument_name LIKE '%WIDE%')
        ORDER BY m.image_time
        """,
        conn,
        parse_dates=["image_time"],
    )
    fig_zoom = px.scatter(
        df_sc,
        x="image_time",
        y="zoom",
        color="regime",
        log_y=True,
        title="Applied magnification z = plate_scale / sigma (log). "
        "Narrow-angle reduces to 0.66; wide-angle enlarges up to 4.95",
    )
    fig_disp = px.scatter(
        df_sc,
        x="image_time",
        y="displayed_diameter_px",
        color="regime",
        log_y=True,
        title="Saturn's displayed diameter (px, log) — must be monotonic in and out",
    )
    _d = df_sc.displayed_diameter_px.values
    _split = int((df_sc.image_time < "1980-11-12 23:46").sum())
    _up = int((np.diff(_d[:_split]) >= 0).sum())
    _dn = int((np.diff(_d[_split:]) <= 0).sum())
    mo.vstack(
        [
            mo.md(
                "## 7. Scale continuity across the camera transitions\n\n"
                "The two cameras' plate scales differ by **7.4956×**, so a hard switch "
                "popped Saturn's apparent size by that factor (`KI-9`). The fix schedules "
                "the *output* scale sigma continuously; displayed diameter is "
                "`theta / sigma`, which has no camera term, so a pop is structurally "
                "impossible rather than merely arranged away.\n\n"
                f"Monotonicity over the rendered set: **{_up}/{_split - 1}** approach steps "
                f"non-decreasing, **{_dn}/{len(_d) - _split - 1}** departure steps "
                f"non-increasing. Displayed diameter spans "
                f"**{_d.min():.0f} → {_d.max():.0f} px**.\n\n"
                "The cost, by design: the approach is compressed ~1.5× and the wide-angle "
                "period bottoms out at 20% of native resolution. Both follow from matching "
                "scale across the 7.5× gap; `SCALE_Z_NA_CUT` trades one against the other."
            ),
            fig_zoom,
            fig_disp,
        ]
    )
    return


if __name__ == "__main__":
    app.run()
