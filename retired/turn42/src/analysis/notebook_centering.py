import marimo

__generated_with = "0.24.0"
app = marimo.App(width="medium")


@app.cell
def _():
    import sys

    import marimo as mo
    import numpy as np
    import pandas as pd
    import plotly.express as px

    sys.path.insert(0, str(mo.notebook_dir()))
    import notebook_helpers as nh

    from voyager_flyby import config, db, export, register

    conn = db.connect()

    df_all = pd.read_sql_query(
        """
        SELECT
          c.product_id, c.cog_row, c.cog_col, c.cog_spread_px, c.cog_edge_dist_px,
          m.image_time, m.instrument_name,
          s.saturn_col, s.saturn_row, s.saturn_eq_radius_px
        FROM image_cog c
        JOIN image_metadata m USING (product_id)
        LEFT JOIN spice_geometry s USING (product_id)
        WHERE c.cog_row IS NOT NULL
        ORDER BY m.image_time
        """,
        conn,
        parse_dates=["image_time"],
    )

    # Restrict to the exact frame list the export would render: is_used, right
    # camera for that date (or the degraded-pointing override), not an
    # excluded filter, and not swallowed by the dwell window. Calling
    # export.select_frames rather than re-deriving that logic here means this
    # can't quietly drift from what inv export actually does.
    _selected_ids = {r["product_id"] for r in export.select_frames(conn)}
    df = df_all[df_all.product_id.isin(_selected_ids)].reset_index(drop=True)

    # "Frame number" here is just the 0-indexed position in this time-ordered,
    # export-selected set -- not necessarily the final video's frame index
    # (the dwell section splices in stills separately), but it is the same
    # frames in the same order.
    df["frame_number"] = df.index

    centre = (config.EXPORT_SOURCE_SIZE - 1) / 2.0
    df["cog_dist_from_centre_px"] = np.hypot(df.cog_col - centre, df.cog_row - centre)
    df["spice_dist_from_centre_px"] = np.hypot(df.saturn_col - centre, df.saturn_row - centre)
    df["cog_spice_disagreement_px"] = np.hypot(
        df.cog_col - df.saturn_col, df.cog_row - df.saturn_row
    )
    _sane_radius = df.saturn_eq_radius_px.where(
        (df.saturn_eq_radius_px > 0) & (df.saturn_eq_radius_px < 20000)
    )
    df["cog_offset_saturn_radii"] = df.cog_dist_from_centre_px / _sane_radius

    mo.md(
        f"# Centering diagnostics — {len(df)} frames "
        f"(of {len(df_all)} with a computed CoG; the rest are excluded by camera "
        "selection, `EXPORT_EXCLUDED_FILTERS`, or the dwell window)\n\n"
        f"Frame centre is taken as `({centre}, {centre})` "
        "(`EXPORT_SOURCE_SIZE`, matching `SPICE_OPTICAL_AXIS_*`). Every plot below "
        "is x-axis `frame_number`, a 0-indexed position over time within "
        "`export.select_frames` — the actual timelapse frame list, not the full "
        "ingested set. Hover any point for its `product_id` and `image_time`.\n\n"
        "**`KI-6`: the brightness centroid is a poor Saturn-centre estimator** — "
        "pulled off-planet by the rings and the lit limb. Where a SPICE prediction "
        "exists, this notebook plots the CoG↔SPICE disagreement directly; large, "
        "sustained disagreement is that bias showing up, not necessarily an error "
        "in either estimate."
    )
    return config, conn, df, mo, nh, np, pd, px, register


@app.cell
def _(np):
    def weighted_moving_average(y, window: int):
        """Gaussian-weighted moving average: nearer frames count for more.

        Edges are handled by dividing by the locally-realised kernel weight
        (rather than plain 'same'-mode convolution, which implicitly zero-pads
        and would drag the average toward zero at both ends) so the window
        shrinks gracefully instead of biasing the boundary.
        """
        window = max(int(window), 1)
        half = window // 2
        sigma = window / 4.0  # ~95% of the kernel's mass sits inside the window
        offsets = np.arange(-half, half + 1)
        kernel = np.exp(-0.5 * (offsets / sigma) ** 2)
        y = np.asarray(y, dtype=np.float64)
        num = np.convolve(y, kernel, mode="same")
        den = np.convolve(np.ones_like(y), kernel, mode="same")
        return num / den

    return (weighted_moving_average,)


@app.cell
def _(df, mo):
    window_selector = mo.ui.number(
        start=3,
        stop=min(len(df), 3000),
        value=150,
        step=1,
        label="Moving-average window (frames; export runs at 30 fps, so 150 ≈ 5 s)",
    )
    window_selector
    return (window_selector,)


@app.cell
def _(df, mo, px, weighted_moving_average, window_selector):
    _ma = weighted_moving_average(df["cog_dist_from_centre_px"], window_selector.value)
    fig_dist = px.scatter(
        df,
        x="frame_number",
        y="cog_dist_from_centre_px",
        color="instrument_name",
        opacity=0.5,
        hover_data=["product_id", "image_time", "cog_edge_dist_px", "cog_spread_px"],
        title="1. Distance from brightness CoG to frame centre (px), with a "
        f"{window_selector.value}-frame Gaussian-weighted moving average",
    )
    fig_dist.add_scatter(
        x=df["frame_number"],
        y=_ma,
        mode="lines",
        line={"color": "black", "width": 3},
        name=f"weighted moving avg ({window_selector.value} fr)",
    )
    mo.vstack(
        [
            mo.md(
                "The black line is a good read on the 'correct' baseline distance at "
                "each point in the encounter: it damps frame-to-frame noise while still "
                "tracking the slow drift as Saturn's apparent position and size change, "
                "without being dragged around by any single outlier frame."
            ),
            fig_dist,
        ]
    )

    fig_dist.update_xaxes(range=[0, 500])
    return


@app.cell
def _(df, mo, px):
    fig_compare = px.scatter(
        df,
        x="frame_number",
        y=["cog_dist_from_centre_px", "spice_dist_from_centre_px"],
        hover_name="product_id",
        title="2. CoG-implied vs SPICE-predicted distance from centre (px) — do the two "
        "estimators of 'where is Saturn' broadly agree?",
    )
    mo.vstack(
        [
            mo.md("Rows without a SPICE prediction simply drop out of the second series."),
            fig_compare,
        ]
    )
    return


@app.cell
def _(df, mo, px):
    _d = df.dropna(subset=["cog_spice_disagreement_px"])
    fig_disagree = px.scatter(
        _d,
        x="frame_number",
        y="cog_spice_disagreement_px",
        hover_data=["product_id", "image_time"],
        title="3. Direct CoG↔SPICE disagreement (px) — the KI-6 bias, isolated",
    )
    mo.vstack(
        [
            mo.md(
                f"**{len(_d)}/{len(df)}** frames have both estimates. "
                f"Median disagreement **{_d.cog_spice_disagreement_px.median():.1f} px**, "
                f"p90 **{_d.cog_spice_disagreement_px.quantile(0.9):.1f} px**."
            ),
            fig_disagree,
        ]
    )
    return


@app.cell
def _(df, mo, px):
    _d = df.dropna(subset=["cog_offset_saturn_radii"])
    fig_radii = px.scatter(
        _d,
        x="frame_number",
        y="cog_offset_saturn_radii",
        log_y=True,
        hover_data=["product_id", "image_time"],
        title="4. CoG offset from centre, in units of Saturn's predicted apparent radius",
    )
    mo.vstack(
        [
            mo.md(
                "Same distance as panel 1, but scaled by how big Saturn is predicted to "
                "look in that frame — a 40 px offset means very different things when "
                "Saturn spans 4000 px near closest approach vs 40 px far from it."
            ),
            fig_radii,
        ]
    )
    return


@app.cell
def _(df, mo, px):
    fig_other = px.scatter(
        df,
        x="frame_number",
        y=["cog_spread_px", "cog_edge_dist_px"],
        hover_name="product_id",
        title="5. cog_spread_px and cog_edge_dist_px vs frame_number, for reference",
    )
    mo.vstack(
        [
            mo.md(
                "Neither is a standalone confidence signal (build.md §4.5 / SPEC.md) — "
                "shown here for cross-reference against the distance panels above."
            ),
            fig_other,
        ]
    )
    return


@app.cell
def _(df, mo):
    frame_selector = mo.ui.number(
        start=0,
        stop=int(df.frame_number.max()),
        value=0,
        step=1,
        label="Frame number to render (0-indexed; see hover text above for product_id/time)",
    )
    frame_selector
    return (frame_selector,)


@app.cell
def _(config, df, frame_selector, mo, nh, np, pd, px):
    _row = df.iloc[int(frame_selector.value)]
    _centre = (config.EXPORT_SOURCE_SIZE - 1) / 2.0
    _image = nh.load_image(_row.product_id)

    fig_frame = px.imshow(
        nh.rescale_for_display(_image), color_continuous_scale="gray", zmin=0, zmax=255
    )
    fig_frame.add_scatter(
        x=[_centre],
        y=[_centre],
        mode="markers",
        marker={"symbol": "cross", "color": "white", "size": 10},
        name="frame centre",
    )
    fig_frame.add_scatter(
        x=[_row.cog_col],
        y=[_row.cog_row],
        mode="markers",
        marker={"color": "red", "size": 28, "line": {"color": "white", "width": 2}},
        name="brightness CoG",
    )
    if np.isfinite(_row.saturn_col) and np.isfinite(_row.saturn_row):
        fig_frame.add_scatter(
            x=[_row.saturn_col],
            y=[_row.saturn_row],
            mode="markers",
            marker={
                "symbol": "x",
                "color": "cyan",
                "size": 14,
                "line": {"color": "black", "width": 1},
            },
            name="SPICE predicted centre",
        )
    fig_frame.update_layout(
        height=720,
        width=720,
        title=f"Frame {frame_selector.value}: {_row.product_id}  ({str(_row.image_time)[:16]})",
    )
    fig_frame.update_xaxes(showticklabels=False)
    fig_frame.update_yaxes(showticklabels=False)

    _spice_line = (
        f"**CoG↔SPICE disagreement:** {_row.cog_spice_disagreement_px:.1f} px  \n"
        if not pd.isna(_row.saturn_col)
        else "**SPICE prediction:** not available for this frame  \n"
    )
    mo.vstack(
        [
            mo.md(
                f"**Distance CoG → centre:** {_row.cog_dist_from_centre_px:.1f} px  \n"
                f"**CoG spread:** {_row.cog_spread_px:.1f} px  \n"
                f"**CoG edge distance:** {_row.cog_edge_dist_px:.1f} px  \n" + _spice_line
            ),
            fig_frame,
        ]
    )
    return


@app.cell
def _(config, conn, df, frame_selector, mo, nh, np, px, register):
    # The real registration answer for the selected frame, straight from the
    # `register` table -- not recomputed, so this can't disagree with what the
    # pipeline actually decided.
    _idx = int(frame_selector.value)
    _row = df.iloc[_idx]
    _reg = conn.execute(
        "SELECT status, agreement, candidate_rank FROM register WHERE product_id = ?",
        (_row.product_id,),
    ).fetchone()

    if _reg is None:
        _output = mo.md(
            "## 6. Registration correlation surface\n\n`register` has no row for this "
            "frame yet -- run `inv register`."
        )
    elif _reg["status"] == "seeded" or _idx == 0:
        _output = mo.md(
            "## 6. Registration correlation surface\n\n"
            f"**{_row.product_id}** is a chain seed (`status='seeded'`): the first frame "
            "of a chain, positioned from SPICE alone with no predecessor to correlate "
            "against. Pick a non-seed frame (most of them) to see a surface."
        )
    else:
        # Rebuild exactly the two working-scale patches `register.py` compared for
        # this pair: the previous frame in the chain (df's ordering matches
        # `export.select_frames`, the same sequence `register` chains over) at its
        # *post-drag* accumulated offset, which is what the search was centred on.
        _prev_row = df.iloc[_idx - 1]
        _sc = {
            r["product_id"]: r
            for r in conn.execute(
                "SELECT product_id, zoom, center_row, center_col FROM saturn_centered_scaled"
                " WHERE product_id IN (?, ?)",
                (_row.product_id, _prev_row.product_id),
            )
        }
        _prev_reg = conn.execute(
            "SELECT canvas_drow, canvas_dcol FROM register WHERE product_id = ?",
            (_prev_row.product_id,),
        ).fetchone()

        _zoom = _sc[_row.product_id]["zoom"] or 1.0
        _prev_zoom = _sc[_prev_row.product_id]["zoom"] or 1.0
        _prev_centre = (
            _sc[_prev_row.product_id]["center_row"]
            + _prev_reg["canvas_drow"] / max(_prev_zoom, 1e-6),
            _sc[_prev_row.product_id]["center_col"]
            + _prev_reg["canvas_dcol"] / max(_prev_zoom, 1e-6),
        )
        _centre = (
            _sc[_row.product_id]["center_row"] + _prev_reg["canvas_drow"] / max(_zoom, 1e-6),
            _sc[_row.product_id]["center_col"] + _prev_reg["canvas_dcol"] / max(_zoom, 1e-6),
        )

        _work = register.work_size(_prev_zoom, _zoom)
        _a = register.prepare_working(
            *register.working_patch(
                nh.load_image(_prev_row.product_id), _prev_zoom, *_prev_centre, _work
            )
        )
        _b = register.prepare_working(
            *register.working_patch(nh.load_image(_row.product_id), _zoom, *_centre, _work)
        )
        _surface = register.correlation_surface(_a, _b)
        _peaks = register.candidate_peaks(
            _surface, config.REGISTER_CANDIDATE_PEAKS, config.REGISTER_PEAK_SEPARATION_PX
        )

        # Crop to the region spanning the origin and every candidate peak (plus a
        # margin), then cap the array size with a stride. The full surface is up
        # to 2048x2048 float64 -- sent as JSON numbers rather than a PNG, since a
        # numeric colorbar/hover needs real values -- which is >30 MB and silently
        # exceeds marimo's per-output size limit (confirmed against a live run:
        # the panel rendered "Your output is too large" instead of a plot). Almost
        # all of that array is uninformative far from any peak anyway, so cropping
        # is a readability win as well as a size fix.
        _half = _work // 2
        _pad = 40
        _pts = [*_peaks, (0.0, 0.0)]
        _r0 = max(0, int(np.floor(min(p[0] for p in _pts))) - _pad + _half)
        _r1 = min(_work, int(np.ceil(max(p[0] for p in _pts))) + _pad + _half)
        _c0 = max(0, int(np.floor(min(p[1] for p in _pts))) - _pad + _half)
        _c1 = min(_work, int(np.ceil(max(p[1] for p in _pts))) + _pad + _half)
        _crop = _surface[_r0:_r1, _c0:_c1]
        _rows_px = np.arange(_r0, _r1) - _half
        _cols_px = np.arange(_c0, _c1) - _half

        _MAX_DIM = 400  # keeps the JSON-encoded array comfortably under the limit
        _step = max(1, max(_crop.shape) // _MAX_DIM)
        if _step > 1:
            _crop = _crop[::_step, ::_step]
            _rows_px, _cols_px = _rows_px[::_step], _cols_px[::_step]

        fig_corr = px.imshow(
            _crop,
            x=_cols_px,
            y=_rows_px,
            color_continuous_scale="RdBu_r",
            labels={
                "x": "dcol shift (working px)",
                "y": "drow shift (working px)",
                "color": "phase corr.",
            },
            title=f"6. Correlation surface, {_prev_row.product_id} → {_row.product_id}  "
            f"(status={_reg['status']}, agreement={_reg['agreement']:.3f}, "
            f"shown at stride {_step})",
        )
        if _peaks:
            _pr, _pc = zip(*_peaks, strict=True)
            fig_corr.add_scatter(
                x=list(_pc),
                y=list(_pr),
                mode="markers",
                marker={"color": "white", "size": 8, "line": {"color": "black", "width": 1}},
                name=f"candidate peaks ({len(_peaks)})",
            )
        _rank = _reg["candidate_rank"]
        if _rank is not None and _rank < len(_peaks):
            _wr, _wc = _peaks[_rank]
            fig_corr.add_scatter(
                x=[_wc],
                y=[_wr],
                mode="markers",
                marker={
                    "color": "red",
                    "size": 18,
                    "symbol": "star",
                    "line": {"color": "white", "width": 1},
                },
                name="chosen shift",
            )
        fig_corr.update_layout(height=650, width=650)

        _unmatched_note = (
            "**UNMATCHED** — no candidate cleared `REGISTER_MIN_AGREEMENT`, so this frame "
            "carries the previous frame's offset forward instead of a fresh measurement.  \n"
            if _reg["status"] == "unmatched"
            else ""
        )
        _output = mo.vstack(
            [
                mo.md(
                    f"**status:** `{_reg['status']}`  \n"
                    f"**agreement:** {_reg['agreement']:.3f} "
                    f"(floor is `REGISTER_MIN_AGREEMENT` = {config.REGISTER_MIN_AGREEMENT}) "
                    "— this is what *chose* the winning peak, not its height (a tall peak can "
                    "still be the wrong one; see `register.py` point 4).  \n"
                    f"**candidates found:** {len(_peaks)}, chose rank {_reg['candidate_rank']}.  \n"
                    + _unmatched_note
                    + "A single sharp, isolated peak is a confident match; several "
                    "comparable peaks or a flat, noisy surface is why a frame's "
                    "registration might be unreliable — this is the actual evidence "
                    "`register.py` decided from, not a re-derivation of it."
                ),
                fig_corr,
            ]
        )

    _output
    return


if __name__ == "__main__":
    app.run()
