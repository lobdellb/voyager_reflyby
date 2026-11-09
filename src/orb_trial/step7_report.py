"""Step 7: turn the stored results into `report/summary.md`, figures and contact sheets.

Reports numbers and leaves the verdict to whoever reads them. Each section states what
its reference is, because nothing here has an independent ground truth:

* "the film" means the current placements, mostly from the correlator. Disagreeing
  with it does not by itself mean the detector is wrong.
* pins are biased both ways: they sit on frames `register` got wrong, but they were
  authored as nudges from `register`'s position, and they carry tens of px of noise.
"""

from __future__ import annotations

import cv2
import numpy as np
import pandas as pd
import plotly.express as px

from orb_trial import config
from orb_trial import frames as fr
from orb_trial import inspect_pair as inspect
from orb_trial import step4_solve as solve
from orb_trial import step6_render as render
from orb_trial import trial_db as tdb

FIGURES = "figures"
SHEETS = "sheets"
LINK_EXAMPLES = "link_examples"


def table(df: pd.DataFrame, digits: int = 1) -> str:
    """A Markdown table, without the optional dependency `DataFrame.to_markdown` needs."""

    def cell(v):
        if isinstance(v, float | np.floating):
            return "n/a" if np.isnan(v) else f"{v:.{digits}f}"
        return str(v)

    head = "| " + " | ".join(map(str, df.columns)) + " |"
    rule = "|" + "|".join("---" for _ in df.columns) + "|"
    rows = ["| " + " | ".join(cell(v) for v in r) + " |" for r in df.itertuples(index=False)]
    return "\n".join([head, rule, *rows])


def error_stats(errors: pd.Series) -> dict:
    e = errors.dropna()
    return {
        "median px": float(e.median()),
        "p90 px": float(e.quantile(0.9)),
        "within 5 px": f"{(e < 5).mean():.0%}",
        "within 10 px": f"{(e < 10).mean():.0%}",
        "within 25 px": f"{(e < 25).mean():.0%}",
    }


def load(conn) -> dict[str, pd.DataFrame]:
    frames = pd.read_sql_query("SELECT * FROM frames ORDER BY idx", conn)
    # a column of NULLs arrives as object dtype, which numpy cannot do arithmetic on
    text_columns = ["product_id", "image_time", "camera", "filter_name"]
    numeric = [c for c in frames.columns if c not in text_columns]
    frames[numeric] = frames[numeric].apply(pd.to_numeric, errors="coerce")
    th = np.radians(frames["rotation_deg"])
    # the film's and register's placements, in the same `y` axes the solve uses
    for name, drow, dcol in (
        ("register", frames["register_drow"].fillna(0.0), frames["register_dcol"].fillna(0.0)),
        (
            "film",
            np.where(
                frames["has_pin"] == 1,
                (frames["pin_center_row"] - frames["center_row"]) * frames["zoom"],
                frames["register_drow"].fillna(0.0),
            ),
            np.where(
                frames["has_pin"] == 1,
                (frames["pin_center_col"] - frames["center_col"]) * frames["zoom"],
                frames["register_dcol"].fillna(0.0),
            ),
        ),
    ):
        frames[f"y_row_{name}"] = np.cos(th) * drow - np.sin(th) * dcol
        frames[f"y_col_{name}"] = np.sin(th) * drow + np.cos(th) * dcol
    return {
        "frames": frames,
        "features": pd.read_sql_query("SELECT * FROM features ORDER BY idx", conn),
        "links": pd.read_sql_query("SELECT * FROM links", conn),
        "results": pd.read_sql_query("SELECT * FROM link_results", conn),
        "pins": pd.read_sql_query("SELECT * FROM pin_eval ORDER BY idx", conn),
        "solutions": pd.read_sql_query("SELECT * FROM solutions", conn),
        "summary": pd.read_sql_query("SELECT * FROM solve_summary", conn),
        "scores": pd.read_sql_query("SELECT * FROM frame_scores", conn),
        "queue": pd.read_sql_query("SELECT * FROM review_queue", conn),
        "blemish": pd.read_sql_query("SELECT * FROM blemish_stats", conn),
    }


def links_with_film_error(d: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Each measured link, with how far it is from what the film's placements imply."""
    f = d["frames"].set_index("idx")
    links = d["links"].copy()
    # a column holding only some NULLs can arrive as object dtype
    measured = ["d_row", "d_col", "inlier_mad_px", "spread_px", "source_shift_px"]
    links[[*measured, "fit_rot_deg", "fit_scale"]] = links[
        [*measured, "fit_rot_deg", "fit_scale"]
    ].apply(pd.to_numeric, errors="coerce")
    for axis in ("row", "col"):
        film = f[f"y_{axis}_film"]
        links[f"film_d_{axis}"] = links["j"].map(film).values - links["i"].map(film).values
    links["y_i_row"] = links["i"].map(f["y_row_film"]).values
    links["y_i_col"] = links["i"].map(f["y_col_film"]).values
    links["film_error_px"] = np.hypot(
        links["d_row"] - links["film_d_row"], links["d_col"] - links["film_d_col"]
    )
    links["zoom"] = links["i"].map(f["zoom"]).values
    both = f["has_pin"] == 1
    links["both_pinned"] = links["i"].map(both).values & links["j"].map(both).values
    return links.merge(d["results"].query("variant == 'all_pins'"), on=["i", "j"], how="left")


def section_coverage(d, links) -> list[str]:
    n = len(d["frames"])
    sol = d["solutions"].query("variant == 'all_pins'")
    used = links["used"] == 1
    lines = ["## 1. Coverage", ""]
    lines.append(
        f"- Frames: {n}. Links attempted: {len(links)}. Usable: {int(used.sum())} "
        f"({used.mean():.0%}). Accepted after the robust fit: "
        f"{int((links['robust_weight'] > config.GOOD_LINK_WEIGHT).sum())}."
    )
    lines.append(
        f"- Keypoints per frame: median {d['features']['n_keypoints'].median():.0f}, "
        f"p10 {d['features']['n_keypoints'].quantile(0.1):.0f}. "
        f"Frames with no usable link: {int((sol['n_links'] == 0).sum())} "
        f"({(sol['n_links'] == 0).mean():.1%}). With no accepted link: "
        f"{int((sol['n_good_links'] == 0).sum())} ({(sol['n_good_links'] == 0).mean():.1%})."
    )
    summary = d["summary"].query("variant == 'all_pins'").iloc[0]
    lines.append(f"- Separate connected groups of frames: {int(summary['n_components'])}.")
    lines.append("")
    rows = []
    groups = {
        "offset": links["offset_frames"],
        "same filter": links["same_filter"].map({1: "same filter", 0: "different filter"}),
        "same camera": links["same_camera"].map({1: "same camera", 0: "camera change"}),
        "zoom": pd.cut(links["zoom"], [0, 1, 3, 100], labels=["zoom<1", "zoom 1-3", "zoom>3"]),
        "base rotation change": pd.cut(
            links["base_drot_deg"].abs(), [-1, 1, 5, 400], labels=["<1 deg", "1-5 deg", ">5 deg"]
        ),
    }
    for label, key in groups.items():
        for value, g in links.groupby(key, observed=True):
            usable = g[g["used"] == 1]
            rows.append(
                {
                    "group": label,
                    "value": value,
                    "links": len(g),
                    "usable": f"{(g['used'] == 1).mean():.0%}",
                    "median error vs film, px": float(usable["film_error_px"].median()),
                    "within 10 px of film": f"{(usable['film_error_px'] < 10).mean():.0%}",
                }
            )
    lines += [table(pd.DataFrame(rows)), ""]
    return lines


def section_link_trust(links) -> list[str]:
    lines = ["## 2. Does the inlier count predict a right link?", ""]
    lines.append("Reference: the current film. Every link with a measured shift is included.\n")
    has = links[links["n_inliers"] > 0]
    bins = [0, 3, 8, 15, 30, 60, 120, 100000]
    labels = ["1-3", "4-8", "9-15", "16-30", "31-60", "61-120", ">120"]
    rows = []
    for value, g in has.groupby(pd.cut(has["n_inliers"], bins, labels=labels), observed=True):
        rows.append(
            {
                "inliers": value,
                "links": len(g),
                "median error px": float(g["film_error_px"].median()),
                "within 3 px": f"{(g['film_error_px'] < 3).mean():.0%}",
                "within 10 px": f"{(g['film_error_px'] < 10).mean():.0%}",
            }
        )
    lines += [table(pd.DataFrame(rows)), ""]
    pinned = links[links["both_pinned"] & (links["used"] == 1)]
    if len(pinned):
        lines.append(
            f"Links between two hand-pinned frames ({len(pinned)}), the only pairs with a "
            f"human reference: median error {pinned['film_error_px'].median():.1f} px, "
            f"{(pinned['film_error_px'] < 10).mean():.0%} within 10 px.\n"
        )
    static = links[(links["used"] == 1) & (links["source_shift_px"] < config.SOURCE_STATIC_PX)]
    moved = static[np.hypot(static["film_d_row"], static["film_d_col"]) > 8]
    lines.append(
        f"Usable links whose inliers sat still in source pixels: {len(static)}. Of those, "
        f"{len(moved)} are on pairs where the film says the scene moved over 8 px, which "
        f"suggests locking onto something fixed to the camera. Of these, "
        f"{(moved['robust_weight'] <= config.GOOD_LINK_WEIGHT).mean() if len(moved) else 0:.0%} "
        f"were rejected by the robust fit.\n"
    )
    return lines


def section_pins(d, links, frames) -> list[str]:
    pins = d["pins"]
    lines = ["## 3. Accuracy at hand-pinned frames", ""]
    lines.append(
        f"{len(pins)} pins, compared in canvas px. **`held out`** used the other pins but "
        "not this one; **`no pins`** used none. Read this with care, because pins are not "
        "ground truth. They sit on frames `register` got wrong, which counts against it. But "
        "they are authored as nudges from `register`'s position, so its error can be near zero "
        "by construction, and they are imprecise, as the pair check below shows.\n"
    )
    pinned = links[links["both_pinned"] & (links["used"] == 1)]
    if len(pinned):
        scores = np.array(
            [_score_candidates(frames[int(r.i)], frames[int(r.j)], r) for r in pinned.itertuples()]
        )
        lines.append(
            f"**Pair check.** {len(pinned)} usable links join two pinned frames. Placing the "
            f"second frame by the link gives a median edge correlation of "
            f"{np.nanmedian(scores[:, 0]):.3f}; placing it by the pins gives "
            f"{np.nanmedian(scores[:, 1]):.3f}. The link wins on "
            f"{int((scores[:, 0] > scores[:, 1]).sum())} of {len(scores)}. Their median "
            f"disagreement is {pinned['film_error_px'].median():.0f} px, a rough sense of how "
            "much noise is in the pins relative to one another.\n"
        )
    columns = {
        "SPICE (base)": "err_base",
        "register": "err_register",
        f"{config.DETECTOR}, no pins": "err_orb_no_pins",
        f"{config.DETECTOR}, pin held out": "err_orb_held_out",
    }
    rows = [{"placement": k, **error_stats(pins[v])} for k, v in columns.items()]
    lines += [table(pd.DataFrame(rows)), ""]
    wins = (pins["err_orb_held_out"] < pins["err_register"]).sum()
    wins_alone = (pins["err_orb_no_pins"] < pins["err_register"]).sum()
    lines.append(
        f"Closer than `register`: held out {int(wins)}/{len(pins)}, no pins "
        f"{int(wins_alone)}/{len(pins)}. "
        f"{int(pins['rotation_or_scale_pin'].sum())} of these pins also carry a rotation or "
        "scale correction, which the solve does not model.\n"
    )
    return lines


def section_queue(d) -> list[str]:
    pins = d["pins"]
    bad = pins[pins["err_orb_held_out"] >= config.PIN_ERROR_BAD_PX]
    lines = ["## 4. Does the review queue find errors?", ""]
    lines.append(
        f"Each held-out pin's rank in the queue built by the solve that did not see it. "
        f"{len(bad)} of {len(pins)} pins are at least {config.PIN_ERROR_BAD_PX:.0f} px off, so "
        'the "right pins" column rests on very few frames. Pins cluster on hard frames, so '
        "this partly measures difficulty rather than error.\n"
    )
    rows = []
    for pct in (1, 5, 10, 20, 50):
        rows.append(
            {
                "review top": f"{pct}%",
                "frames": int(len(d["frames"]) * pct / 100),
                "wrong pins caught": f"{(bad['queue_rank_pct_held_out'] <= pct).mean():.0%}"
                if len(bad)
                else "n/a",
                "right pins also in it": (
                    f"{(pins.drop(bad.index)['queue_rank_pct_held_out'] <= pct).mean():.0%}"
                    if len(pins) > len(bad)
                    else "n/a"
                ),
            }
        )
    lines += [table(pd.DataFrame(rows)), ""]
    queue = d["queue"].query("variant == 'all_pins'")
    n = len(d["frames"])
    top = queue[queue["rank"] < n * 0.05]
    hard = ((top["idx"] >= 4000) & (top["idx"] < 6000)).mean()
    lines.append(
        f"{hard:.0%} of the top 5% of the queue lies in frames 4000-6000, which are "
        f'{2000 / n:.0%} of the film, so much of what it says is "this stretch is hard".\n'
    )
    if not d["scores"].empty:
        wide = d["scores"].pivot(index="idx", columns="placement", values="edge_ncc")
        joined = queue.set_index("idx").join(wide[config.PLACEMENT_ALL_PINS].rename("edge"))
        low = joined[joined["edge"] < 0.2]
        caught = [f"top {p}%: {(low['rank'] < n * p / 100).mean():.0%}" for p in (5, 10, 20)]
        lines.append(
            f"A second test without pins: the {len(low)} frames whose {config.DETECTOR} "
            f"placement scores under "
            f"0.2 edge correlation with the previous frame. Caught by the queue in "
            f"{', '.join(caught)}. The queue and this score both follow link failure, so they "
            "are not independent.\n"
        )
    return lines


def section_pixels(d) -> list[str]:
    scores = d["scores"]
    lines = ["## 5. Pixels: does each frame line up with the previous one?", ""]
    if scores.empty:
        return [*lines, "Not rendered.\n"]
    lines.append(
        "Edge correlation between consecutive rendered frames. `register` directly maximizes "
        "a similar measure, so it has a home advantage here.\n"
    )
    rows = []
    wide = scores.pivot(index="idx", columns="placement", values="edge_ncc")
    for name in (
        "base",
        "register_only",
        "film_final",
        config.PLACEMENT_NO_PINS,
        config.PLACEMENT_ALL_PINS,
    ):
        s = wide[name].dropna()
        rows.append(
            {
                "placement": name,
                "median": float(s.median()),
                "p10": float(s.quantile(0.1)),
                "p1": float(s.quantile(0.01)),
                "frames under 0.2": int((s < 0.2).sum()),
            }
        )
    lines += [table(pd.DataFrame(rows), digits=3), ""]
    diff = (wide[config.PLACEMENT_ALL_PINS] - wide["film_final"]).dropna()
    lines.append(
        f"{config.DETECTOR} + pins vs. current film, per frame: better by more than 0.05 on "
        f"{(diff > 0.05).mean():.1%}, worse by more than 0.05 on {(diff < -0.05).mean():.1%}.\n"
    )
    lines += ["By part of the film:", "", table(pixels_by_region(d), digits=3), ""]
    return lines


REGION_EDGES = (0, 4000, 4500, 5000, 5500, 6000, 8808)


def pixels_by_region(d) -> pd.DataFrame:
    """The headline numbers per stretch of film, since the failures are not evenly spread."""
    wide = d["scores"].pivot(index="idx", columns="placement", values="edge_ncc")
    sol = d["solutions"].query("variant == 'all_pins'").set_index("idx")
    zoom = d["frames"].set_index("idx")["zoom"]
    rows = []
    for lo, hi in zip(REGION_EDGES[:-1], REGION_EDGES[1:], strict=True):
        part = wide[(wide.index >= lo) & (wide.index < hi)]
        in_sol = sol[(sol.index >= lo) & (sol.index < hi)]
        rows.append(
            {
                "frames": f"{lo}-{hi}",
                "median zoom": float(zoom[(zoom.index >= lo) & (zoom.index < hi)].median()),
                "no accepted link": f"{(in_sol['n_good_links'] == 0).mean():.0%}",
                "film median": float(part["film_final"].median()),
                f"{config.DETECTOR} median": float(part[config.PLACEMENT_ALL_PINS].median()),
                "film under 0.2": int((part["film_final"] < 0.2).sum()),
                f"{config.DETECTOR} under 0.2": int((part[config.PLACEMENT_ALL_PINS] < 0.2).sum()),
            }
        )
    return pd.DataFrame(rows)


def _y(solutions: pd.DataFrame, variant: str) -> np.ndarray:
    s = solutions[solutions["variant"] == variant].sort_values("idx")
    return s[["y_row", "y_col"]].to_numpy()


def section_disagreement(d) -> list[str]:
    f = d["frames"]
    sol = d["solutions"]
    register = f[["y_row_register", "y_col_register"]].to_numpy()
    film = f[["y_row_film", "y_col_film"]].to_numpy()
    alone = np.linalg.norm(_y(sol, "no_pins") - register, axis=1)
    pinned = np.linalg.norm(_y(sol, "all_pins") - film, axis=1)
    no_robust = np.linalg.norm(_y(sol, "all_pins_no_robust") - film, axis=1)
    rows = []
    for name, e in (
        (f"{config.DETECTOR} no pins vs register", alone),
        (f"{config.DETECTOR} + pins vs film", pinned),
        (f"{config.DETECTOR} + pins without robust step vs film", no_robust),
    ):
        rows.append(
            {
                "comparison": name,
                "median px": float(np.median(e)),
                "p90 px": float(np.percentile(e, 90)),
                "p99 px": float(np.percentile(e, 99)),
                "over 25 px": int((e > 25).sum()),
                "over 100 px": int((e > 100).sum()),
            }
        )
    lines = ["## 6. Where the solve and the current placements differ", ""]
    lines.append(
        f"A difference is not automatically a {config.DETECTOR} error: either side could be "
        f"wrong.\n"
    )
    lines += [table(pd.DataFrame(rows)), ""]
    rows = []
    for name in sorted(v for v in sol["variant"].unique() if v.startswith("no_pins")):
        e = np.linalg.norm(_y(sol, name) - register, axis=1)
        rows.append({"solve": name, "median px vs register": float(np.median(e))})
    lines += ["CoG pull strength (default lambda is the plain `no_pins`):", ""]
    lines += [table(pd.DataFrame(rows)), ""]
    return lines


def head_to_head(links: pd.DataFrame, frames: list[fr.Frame], per_group: int = 60) -> pd.DataFrame:
    """Where a link and the film disagree, which shift really lines the two frames up?

    Frame i stays where the film puts it. Frame j is placed by the link's shift, then by the
    film's, and each is scored on edge correlation. This uses pixels and neither side's own
    measure, so it can say which of the two is right, unlike the error tables above.
    """
    used = links[(links["used"] == 1) & (links["film_error_px"] >= 5.0)]
    zoom_group = pd.cut(used["zoom"], [0, 1, 3, 100], labels=["zoom<1", "zoom 1-3", "zoom>3"])
    length_group = used["offset_frames"].map(lambda o: "offset 1" if o == 1 else "offset 8")
    wanted = used[used["offset_frames"].isin([1, 8])]
    rows = []
    for (zoom, length), group in wanted.groupby(
        [zoom_group.loc[wanted.index], length_group.loc[wanted.index]], observed=True
    ):
        sample = group.sample(min(per_group, len(group)), random_state=3)
        scores = []
        for r in sample.itertuples():
            scores.append(_score_candidates(frames[int(r.i)], frames[int(r.j)], r))
        scores = np.array(scores)
        rows.append(
            {
                "zoom": zoom,
                "link length": length,
                "disagreeing links": len(group),
                "sampled": len(sample),
                "median disagreement px": float(sample["film_error_px"].median()),
                "edge corr, link's shift": float(np.nanmedian(scores[:, 0])),
                "edge corr, film's shift": float(np.nanmedian(scores[:, 1])),
                "link's shift better": f"{np.mean(scores[:, 0] > scores[:, 1]):.0%}",
            }
        )
    return pd.DataFrame(rows)


def _score_candidates(fi: fr.Frame, fj: fr.Frame, link) -> tuple[float, float]:
    pane = 1000
    panes = {}
    for f in (fi, fj):
        image = fr.load_image(f.product_id)
        valid = fr.valid_mask(image)
        lo, hi = np.percentile(image[valid], (1, 99.5)) if valid.any() else (0.0, 1.0)
        panes[f.index] = render.display_values(image, lo, hi)
    y_i = np.array([link.y_i_row, link.y_i_col])
    center_i = fr.center_from_x(fr.from_rotated(y_i, fi.base.rotation_deg), fi.base)
    fixed = render.place(
        panes[fi.index], fi.base._replace(center_row=center_i[0], center_col=center_i[1]), pane
    )
    out = []
    for shift in ((link.d_row, link.d_col), (link.film_d_row, link.film_d_col)):
        x = fr.from_rotated(y_i + np.array(shift), fj.base.rotation_deg)
        center = fr.center_from_x(x, fj.base)
        moved = render.place(
            panes[fj.index], fj.base._replace(center_row=center[0], center_col=center[1]), pane
        )
        out.append(render.score_pair(fixed, moved)[1])
    return out[0], out[1]


def section_head_to_head(links, frames, per_group: int = 60) -> list[str]:
    lines = ["## 2b. Where a link and the film disagree, which lines the frames up better?", ""]
    lines.append(
        "Frame i is held at the film's position, and frame j is placed by each shift. Only "
        "usable links at least 5 px from the film are included, so this says nothing about the "
        "many links that agree with it.\n"
    )
    return [*lines, table(head_to_head(links, frames, per_group), digits=3), ""]


def holdout_by_cog_pull(conn, frames, pins_table: pd.DataFrame) -> pd.DataFrame:
    """Held-out pin error at several CoG pull strengths. Solved here and not stored."""
    links, _ = solve.load_links(conn)
    pins = solve.pin_targets(frames)
    prior = solve.cog_targets(frames)
    folds = solve.fold_of(list(pins))
    rows = []
    for lam in (1e-5, 1e-4, 1e-3, 1e-2, 1e-1, 1.0):
        errors = {}
        for k in range(config.N_FOLDS):
            anchors = {i: t for i, t in pins.items() if folds[i] != k}
            y = solve.solve(len(frames), links, anchors, prior, cog_lambda=lam).y
            for i, target in pins.items():
                if folds[i] == k:
                    errors[i] = float(np.linalg.norm(y[i] - target))
        series = pd.Series(errors).sort_index()
        by_pin = pins_table.set_index("idx").loc[series.index]
        linked = by_pin["n_good_links_held_out"] > 0
        closer = (series < by_pin["err_register"]).sum()
        rows.append(
            {
                "CoG lambda": f"{lam:g}",
                **error_stats(series),
                "median, frames with links": float(series[linked].median()),
                "closer than register": f"{int(closer)}/{len(series)}",
            }
        )
    return pd.DataFrame(rows)


def section_holdout_by_cog_pull(conn, frames, d) -> list[str]:
    lines = ["### Held-out pins by CoG pull strength", ""]
    lines.append(
        f"The default is {config.COG_LAMBDA:g}. These numbers were not used to pick it. A "
        "stronger pull holds absolute position better but bends frame-to-frame alignment, "
        "and this table measures only the first of those.\n"
    )
    return [*lines, table(holdout_by_cog_pull(conn, frames, d["pins"])), ""]


def figures(d, links) -> None:
    out = config.REPORT_DIR / FIGURES
    out.mkdir(parents=True, exist_ok=True)

    def save(figure, name: str) -> None:
        figure.write_html(out / f"{name}.html", include_plotlyjs="cdn")

    f = d["frames"]
    sol = d["solutions"].query("variant == 'all_pins'").merge(f[["idx", "image_time"]], on="idx")
    save(
        px.scatter(d["features"], x="idx", y="n_keypoints", title="Keypoints per frame"),
        "keypoints",
    )
    rolling = sol.assign(good=sol["n_good_links"].rolling(25, center=True).mean())
    save(
        px.line(rolling, x="idx", y="good", title="Accepted links per frame (25-frame mean)"),
        "accepted_links",
    )
    measured = links[links["n_inliers"] > 0]
    sample = measured.sample(min(8000, len(measured)), random_state=1)
    save(
        px.scatter(
            sample,
            x="n_inliers",
            y="film_error_px",
            color="offset_frames",
            log_x=True,
            log_y=True,
            title="Link inliers vs. error against the current film",
        ),
        "inliers_vs_error",
    )
    pins = d["pins"]
    save(
        px.scatter(
            pins,
            x="err_register",
            y="err_orb_held_out",
            hover_data=["idx"],
            log_x=True,
            log_y=True,
            title=(
                f"Pins: register error vs. {config.DETECTOR} held-out error "
                f"(below the diagonal, {config.DETECTOR} is closer)"
            ),
        ),
        "pin_errors",
    )
    register = f[["y_row_register", "y_col_register"]].to_numpy()
    film = f[["y_row_film", "y_col_film"]].to_numpy()
    gaps = pd.DataFrame(
        {
            "idx": f["idx"],
            f"{config.DETECTOR} no pins vs register": np.linalg.norm(
                _y(d["solutions"], "no_pins") - register, axis=1
            ),
            f"{config.DETECTOR} + pins vs film": np.linalg.norm(
                _y(d["solutions"], "all_pins") - film, axis=1
            ),
        }
    )
    save(
        px.line(
            gaps, x="idx", y=gaps.columns[1:], log_y=True, title="Solve vs. current placements"
        ),
        "disagreement",
    )
    used = links[links["used"] == 1]
    save(
        px.histogram(
            used,
            x=np.log10(used["residual_px"].clip(lower=1e-3)),
            title="Link residual after the fit, log10 px",
        ),
        "residuals",
    )
    if not d["scores"].empty:
        wide = d["scores"].pivot(index="idx", columns="placement", values="edge_ncc")
        smooth = wide[
            ["register_only", "film_final", config.PLACEMENT_NO_PINS, config.PLACEMENT_ALL_PINS]
        ]
        smooth = smooth.rolling(51, center=True, min_periods=10).median().reset_index()
        save(
            px.line(
                smooth, x="idx", y=smooth.columns[1:], title="Edge correlation with prev frame"
            ),
            "edge_correlation",
        )
    fit = links[links["n_inliers"] >= config.MIN_INLIERS]
    save(
        px.histogram(fit, x="fit_rot_deg", nbins=200, title="Rotation left over in accepted links"),
        "leftover_rotation",
    )


def contact_sheet(tiles: list[np.ndarray], path, cols: int = 4) -> None:
    if not tiles:
        return
    rows = []
    blank = np.zeros_like(tiles[0])
    for start in range(0, len(tiles), cols):
        row = tiles[start : start + cols]
        row += [blank] * (cols - len(row))
        rows.append(np.hstack(row))
    cv2.imwrite(str(path), np.vstack(rows))


def overlay_tile(frames, placements, idx: int, name: str, size: int, caption: str) -> np.ndarray:
    """Frame `idx` (cyan) over the previous frame (red) under one placement."""
    prior = max(idx - 1, 0)
    panes = []
    for k in (prior, idx):
        image = fr.load_image(frames[k].product_id)
        valid = fr.valid_mask(image)
        lo, hi = np.percentile(image[valid], (1, 99.5)) if valid.any() else (0.0, 1.0)
        panes.append(render.place(render.display_values(image, lo, hi), placements[name][k], size))
    tile = inspect.overlay(panes[0], panes[1]).copy()
    cv2.putText(tile, caption, (4, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.38, (255, 255, 255), 1)
    return tile


def sheets(conn, d, links, frames) -> None:
    out = config.REPORT_DIR / SHEETS
    out.mkdir(parents=True, exist_ok=True)
    placements = render.placements_for(conn, frames)
    size = 320

    queue = d["queue"].query("variant == 'all_pins'").sort_values("rank").head(48)
    contact_sheet(
        [
            overlay_tile(
                frames,
                placements,
                int(r.idx),
                config.PLACEMENT_ALL_PINS,
                size,
                f"{r.idx} q{r.score:.2f}",
            )
            for r in queue.itertuples()
        ],
        out / "review_queue_top48.png",
        cols=8,
    )

    film = d["frames"][["y_row_film", "y_col_film"]].to_numpy()
    gap = np.linalg.norm(_y(d["solutions"], "all_pins") - film, axis=1)
    tiles = []
    for idx in np.argsort(-gap)[:16]:
        i = int(idx)
        for name in ("film_final", config.PLACEMENT_ALL_PINS):
            tiles.append(
                overlay_tile(frames, placements, i, name, size, f"{i} {name} {gap[i]:.0f}")
            )
    contact_sheet(tiles, out / "biggest_disagreements.png", cols=8)

    bad = d["pins"].sort_values("err_orb_held_out", ascending=False).head(16)
    tiles = []
    for r in bad.itertuples():
        i = int(r.idx)
        label = f"{i} held {r.err_orb_held_out:.0f}px reg {r.err_register:.0f}px"
        tiles.append(overlay_tile(frames, placements, i, "film_final", size, label))
    contact_sheet(tiles, out / "worst_held_out_pins.png", cols=8)

    # a random spread of ordinary frames, so a viewer does not see only the failures
    rng = np.random.default_rng(config.FOLD_SEED)
    tiles = [
        overlay_tile(frames, placements, int(i), config.PLACEMENT_ALL_PINS, size, f"{int(i)}")
        for i in np.sort(rng.choice(len(frames) - 1, size=48, replace=False)) + 1
    ]
    contact_sheet(tiles, out / "random_frames.png", cols=8)

    examples = config.REPORT_DIR / LINK_EXAMPLES
    examples.mkdir(parents=True, exist_ok=True)
    used = links[links["used"] == 1]
    classes = {
        "typical_good": used[used["film_error_px"] < 3],
        "many_inliers_but_differs_from_film": used[
            (used["n_inliers"] >= 30) & (used["film_error_px"] > 50)
        ].sort_values("n_inliers", ascending=False),
        "rejected_by_robust_fit": used[used["robust_weight"] <= config.GOOD_LINK_WEIGHT],
        "no_usable_link": links[links["used"] == 0],
    }
    for name, rows in classes.items():
        for r in rows.sample(min(4, len(rows)), random_state=2).itertuples():
            picture = inspect.draw(int(r.i), int(r.j), conn, frames, placements=placements)
            cv2.imwrite(str(examples / f"{name}_{r.i}_{r.j}.png"), picture)


def run(limit: int | None = None) -> None:
    config.REPORT_DIR.mkdir(parents=True, exist_ok=True)
    conn = tdb.connect()
    frames = fr.load_frames(limit=limit)
    d = load(conn)
    links = links_with_film_error(d)
    lines = [
        f"# {config.DETECTOR} trial: results",
        "",
        "Generated by `orb_trial.step7_report`. See `turns/37/brief.md` for the questions.",
        "",
        f"Videos: `video/film_vs_{config.TAG}_all_pins.mp4`, "
        f"`video/register_vs_{config.TAG}_no_pins.mp4`. "
        "Interactive figures: `report/figures/`. Contact sheets: `report/sheets/`, where red "
        "and cyan fringes mean two frames do not line up. Single links: "
        f"`report/link_examples/`, or `inv {config.TAG}-trial-inspect --first N --second M`.",
        "",
    ]
    lines += section_coverage(d, links)
    lines += section_link_trust(links)
    lines += section_head_to_head(links, frames)
    lines += section_pins(d, links, frames)
    lines += section_holdout_by_cog_pull(conn, frames, d)
    lines += section_queue(d)
    lines += section_pixels(d)
    lines += section_disagreement(d)
    lines += ["## 7. Blemish filter", "", table(d["blemish"]), ""]
    path = config.REPORT_DIR / "summary.md"
    path.write_text("\n".join(lines) + "\n")
    figures(d, links)
    sheets(conn, d, links, frames)
    print(f"[report] {path}", flush=True)


if __name__ == "__main__":
    run()
