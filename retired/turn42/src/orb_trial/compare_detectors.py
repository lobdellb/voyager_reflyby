"""ORB against SIFT, once both trials have run.

Reads both trials' databases read-only and writes `data/cache/trial_comparison/`:
`comparison.md` and `orb_vs_sift_all_pins.mp4`. Neither detector is treated as the truth: where
they disagree, the pixel test scores each shift, and the video is there to be watched.

    uv run python -m orb_trial.compare_detectors
    uv run python -m orb_trial.compare_detectors --no-video
"""

from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from orb_trial import config
from orb_trial import frames as fr
from orb_trial import step6_render as render
from orb_trial import step7_report as report
from voyager_flyby import config as pipeline_config

CACHE = pipeline_config.REPO_ROOT / "data/cache"
OUT_DIR = CACHE / "trial_comparison"
DETECTORS = ("ORB", "SIFT")
# 4710-5060 is the stretch Bryce picked out by eye in the ORB video (2:37-2:49)
REGIONS = ((0, 4710), (4710, 5060), (5060, 5500), (5500, 6000), (6000, 10**9))
HARD = (4710, 5060)
DISAGREE_PX = 5.0
PER_REGION = 60


def region_name(start: int, stop: int) -> str:
    return f"{start}+" if stop >= 10**9 else f"{start}-{stop}"


def region_of(index: pd.Series) -> pd.Series:
    """Which of REGIONS each frame index falls in."""
    edges = [r[0] for r in REGIONS] + [REGIONS[-1][1]]
    labels = [region_name(*r) for r in REGIONS]
    return pd.cut(index, edges, right=False, labels=labels)


def connect(detector: str) -> sqlite3.Connection:
    path = CACHE / f"{detector.lower()}_trial" / config.DB_PATH.name
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def usable(links: pd.DataFrame) -> pd.Series:
    """The same rule as `step4_solve.why_unused`, on a whole table."""
    return (links["n_inliers"] >= config.MIN_INLIERS) & (
        links["n_inliers"] >= config.MIN_INLIER_RATIO_OVER_RUNNER_UP * links["n_runner_up"]
    )


def pins_needed(links: pd.DataFrame, pinned: np.ndarray, start: int, stop: int) -> dict[str, int]:
    """The fewest new pins that would reach every frame in a stretch, if its links are right.

    One per connected group of frames with no pin in it. A floor, because some links are wrong.
    """
    inside = links[(links["i"] >= start) & (links["j"] < stop)]
    n = stop - start
    graph = coo_matrix(
        (np.ones(len(inside)), (inside["i"] - start, inside["j"] - start)), shape=(n, n)
    )
    n_groups, group = connected_components(graph, directed=False)
    has_pin = np.zeros(n_groups, dtype=bool)
    has_pin[group[pinned[start:stop]]] = True
    return {
        "unpinned frames": int((~pinned[start:stop]).sum()),
        "groups": n_groups,
        "single frames": int((np.bincount(group, minlength=n_groups) == 1).sum()),
        "new pins needed, at least": int((~has_pin).sum()),
    }


def load_all(detector: str) -> dict:
    conn = connect(detector)
    sql = {
        "links": "SELECT * FROM links",
        "features": "SELECT * FROM features",
        "solutions": "SELECT * FROM solutions WHERE variant = 'all_pins'",
        "results": "SELECT * FROM link_results WHERE variant = 'all_pins'",
        "scores": "SELECT idx, placement, edge_ncc FROM frame_scores",
        "pins": "SELECT * FROM pin_eval",
        "queue": "SELECT idx, rank FROM review_queue WHERE variant = 'all_pins'",
    }
    out = {name: pd.read_sql(query, conn) for name, query in sql.items()}
    out["conn"] = conn
    out["links"]["usable"] = usable(out["links"])
    out["wide"] = out["scores"].pivot(index="idx", columns="placement", values="edge_ncc")
    return out


def section_cost(data: dict) -> list[str]:
    rows = []
    for name, d in data.items():
        folder = CACHE / f"{name.lower()}_trial" / "features"
        size = sum(p.stat().st_size for p in folder.glob("*.npz")) / 1e9
        rows.append(
            {
                "detector": name,
                "keypoints, total (M)": d["features"]["n_keypoints"].sum() / 1e6,
                "keypoints, median per frame": d["features"]["n_keypoints"].median(),
                "features, CPU-hours": d["features"]["seconds"].sum() / 3600,
                "links, CPU-hours": d["links"]["seconds"].sum() / 3600,
                "feature files, GB": size,
            }
        )
    note = "CPU-hours sum each frame's or pair's own time. Wall-clock times are in `turns/38/`."
    return ["## 1. Cost", "", note, "", report.table(pd.DataFrame(rows), 2), ""]


def section_coverage(data: dict) -> list[str]:
    film = next(iter(data.values()))["wide"]["film_final"]
    rows = []
    for start, stop in REGIONS:
        row = {"frames": region_name(start, stop)}
        row["film edge"] = film[(film.index >= start) & (film.index < stop)].median()
        for name, d in data.items():
            links = d["links"][(d["links"]["i"] >= start) & (d["links"]["i"] < stop)]
            sol = d["solutions"][(d["solutions"]["idx"] >= start) & (d["solutions"]["idx"] < stop)]
            edge = d["wide"][f"{name.lower()}_all_pins"]
            edge = edge[(edge.index >= start) & (edge.index < stop)]
            row[f"{name} links usable"] = f"{links['usable'].mean():.0%}"
            row[f"{name} median inliers"] = links["n_inliers"].median()
            row[f"{name} frames, no accepted link"] = int((sol["n_good_links"] == 0).sum())
            row[f"{name} edge"] = edge.median()
            row[f"{name} under 0.2"] = int((edge < 0.2).sum())
        rows.append(row)
    return [
        "## 2. Coverage by stretch",
        "",
        "`edge` is median edge correlation with the previous frame. In turn 37 it disagreed with "
        "Bryce's eye over frames 5070-6000, so it is a hint and not a verdict.",
        "",
        report.table(pd.DataFrame(rows), 3),
        "",
    ]


def merged_links(data: dict) -> pd.DataFrame:
    keep = ["i", "j", "n_inliers", "d_row", "d_col", "usable", "offset_frames"]
    merged = data["ORB"]["links"][keep].merge(
        data["SIFT"]["links"][keep], on=["i", "j", "offset_frames"], suffixes=("_orb", "_sift")
    )
    merged["gap_px"] = np.hypot(
        merged["d_row_orb"] - merged["d_row_sift"], merged["d_col_orb"] - merged["d_col_sift"]
    )
    merged["region"] = region_of(merged["i"])
    return merged


def section_agreement(merged: pd.DataFrame) -> list[str]:
    rows = []
    for region, part in merged.groupby("region", observed=True):
        both = part[part["usable_orb"] & part["usable_sift"]]
        rows.append(
            {
                "frames": region,
                "pairs": len(part),
                "both usable": len(both),
                "ORB only": int((part["usable_orb"] & ~part["usable_sift"]).sum()),
                "SIFT only": int((~part["usable_orb"] & part["usable_sift"]).sum()),
                "neither": int((~part["usable_orb"] & ~part["usable_sift"]).sum()),
                "median gap px": both["gap_px"].median(),
                "within 3 px": f"{(both['gap_px'] < 3).mean():.0%}",
                "over 25 px": int((both["gap_px"] > 25).sum()),
            }
        )
    return [
        "## 3. Do the two detectors measure the same shift?",
        "",
        report.table(pd.DataFrame(rows), 1),
        "",
    ]


def film_y(frames: list[fr.Frame]) -> np.ndarray:
    placements = render.placements_for_film(frames)
    return np.array(
        [
            fr.to_rotated(
                fr.x_from_center((t.center_row, t.center_col), f.base), f.base.rotation_deg
            )
            for f, t in zip(frames, placements, strict=True)
        ]
    )


def pixel_test(merged: pd.DataFrame, frames: list[fr.Frame]) -> pd.DataFrame:
    """Where both have a link and disagree, which shift really lines the frames up?

    Frame i stays where the film puts it, and frame j is placed by each detector's shift.
    """
    y = film_y(frames)
    wanted = merged[
        merged["usable_orb"] & merged["usable_sift"] & (merged["gap_px"] >= DISAGREE_PX)
    ]
    rows = []
    for region, part in wanted.groupby("region", observed=True):
        sample = part.sample(min(PER_REGION, len(part)), random_state=38)
        scores = []
        for r in sample.itertuples():
            candidate = pd.Series(
                {
                    "y_i_row": y[r.i, 0],
                    "y_i_col": y[r.i, 1],
                    "d_row": r.d_row_orb,
                    "d_col": r.d_col_orb,
                    "film_d_row": r.d_row_sift,
                    "film_d_col": r.d_col_sift,
                }
            )
            scores.append(report._score_candidates(frames[r.i], frames[r.j], candidate))
        scores = np.array(scores)
        rows.append(
            {
                "frames": region,
                "disagreeing links": len(part),
                "sampled": len(sample),
                "median gap px": sample["gap_px"].median(),
                "edge, ORB's shift": float(np.nanmedian(scores[:, 0])),
                "edge, SIFT's shift": float(np.nanmedian(scores[:, 1])),
                "ORB better": f"{np.mean(scores[:, 0] > scores[:, 1]):.0%}",
                "SIFT better": f"{np.mean(scores[:, 1] > scores[:, 0]):.0%}",
            }
        )
    return pd.DataFrame(rows)


def section_pixels(merged: pd.DataFrame, frames: list[fr.Frame]) -> list[str]:
    return [
        f"## 4. Where they disagree by {DISAGREE_PX:.0f} px or more, which lines frames up better?",
        "",
        report.table(pixel_test(merged, frames), 3),
        "",
    ]


def section_pins(data: dict) -> list[str]:
    orb, sift = data["ORB"]["pins"], data["SIFT"]["pins"]
    both = orb[["idx", "err_base", "err_register"]].merge(
        orb[["idx", "err_orb_held_out", "err_orb_no_pins"]].rename(
            columns={"err_orb_held_out": "orb_held", "err_orb_no_pins": "orb_alone"}
        )
    )
    both = both.merge(
        sift[["idx", "err_orb_held_out", "err_orb_no_pins"]].rename(
            columns={"err_orb_held_out": "sift_held", "err_orb_no_pins": "sift_alone"}
        )
    )
    columns = {
        "SPICE": "err_base",
        "register": "err_register",
        "ORB, pin held out": "orb_held",
        "SIFT, pin held out": "sift_held",
        "ORB, no pins": "orb_alone",
        "SIFT, no pins": "sift_alone",
    }
    rows = [{"placement": k, **report.error_stats(both[v])} for k, v in columns.items()]
    closer = int((both["sift_held"] < both["orb_held"]).sum())
    return [
        "## 5. Hand pins",
        "",
        "Pins carry tens of px of noise and lean toward `register` (`KI-59`).",
        "",
        report.table(pd.DataFrame(rows)),
        "",
        f"SIFT is closer than ORB on {closer} of {len(both)} pins, each held out.",
        "",
    ]


def section_placements(data: dict) -> list[str]:
    orb = data["ORB"]["solutions"].set_index("idx")
    sift = data["SIFT"]["solutions"].set_index("idx")
    gap = np.hypot(orb["y_row"] - sift["y_row"], orb["y_col"] - sift["y_col"])
    rows = []
    for region, part in gap.groupby(
        region_of(pd.Series(gap.index, index=gap.index)), observed=True
    ):
        rows.append(
            {
                "frames": region,
                "median px": part.median(),
                "90th percentile px": part.quantile(0.9),
                "over 25 px": int((part > 25).sum()),
                "over 100 px": int((part > 100).sum()),
            }
        )
    return [
        "## 6. How far apart do the two solves put each frame?",
        "",
        "With pins, in canvas px. This locates the frames worth watching in the video.",
        "",
        report.table(pd.DataFrame(rows), 1),
        "",
    ]


def accepted(d: dict) -> pd.DataFrame:
    results = d["results"]
    return results[(results["used"] == 1) & (results["robust_weight"] >= config.GOOD_LINK_WEIGHT)]


def section_hard_stretch(data: dict, frames: list[fr.Frame]) -> list[str]:
    start, stop = HARD
    pinned = np.array([f.pin is not None for f in frames])
    sets = {name: accepted(d)[["i", "j"]] for name, d in data.items()}
    sets["both combined"] = pd.concat(sets.values()).drop_duplicates()
    rows = [
        {"links from": name, **pins_needed(links, pinned, start, stop)}
        for name, links in sets.items()
    ]
    queue_rows = []
    n = len(frames)
    for name, d in data.items():
        q = d["queue"]
        hard = (q["idx"] >= start) & (q["idx"] < stop)
        row = {"detector": name}
        for pct in (2, 5, 10, 20):
            row[f"top {pct}%"] = f"{(q.loc[hard, 'rank'] < n * pct / 100).mean():.0%}"
        queue_rows.append(row)
    return [
        f"## 7. Frames {start}-{stop}, the stretch picked out by eye",
        "",
        "Hand pins needed, counting only links the solve accepted. A combined row shows what "
        "feeding both detectors' links into one solve could do; that solve has not been run.",
        "",
        report.table(pd.DataFrame(rows)),
        "",
        "How much of the stretch each review queue reaches:",
        "",
        report.table(pd.DataFrame(queue_rows)),
        "",
    ]


def write_video(data: dict, frames: list[fr.Frame]) -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / "orb_vs_sift_all_pins.mp4"
    placements = {n: render.solved_placements(data[n]["conn"], frames, "all_pins") for n in data}
    pipeline = fr.connect_pipeline_readonly()
    norm = {
        r["product_id"]: (r["p01"], r["p99"])
        for r in pipeline.execute("SELECT product_id, p01, p99 FROM histogram_norm")
    }
    pipeline.close()
    pane = config.RENDER_PANE_PX
    writer = render.ffmpeg_writer(path, pane * 2, pane)
    for f in frames:
        p01, p99 = norm[f.product_id]
        values = render.display_values(fr.load_image(f.product_id), p01, p99)
        tiles = []
        for name in DETECTORS:
            tile = render.to_u8(render.place(values, placements[name][f.index], pane))
            header = f"{f.index} {f.product_id[:8]} {f.image_time[:16]}"
            render.add_label(tile, [f"{name} solve + pins", header if name == "ORB" else ""])
            tiles.append(tile)
        writer.stdin.write(np.hstack(tiles).tobytes())
        if f.index % 500 == 0:
            print(f"[compare] video {f.index}/{len(frames)}", flush=True)
    writer.stdin.close()
    if writer.wait() != 0:
        raise SystemExit("ffmpeg failed on the comparison video")
    return path


def run(video: bool = True) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    frames = fr.load_frames()
    data = {name: load_all(name) for name in DETECTORS}
    merged = merged_links(data)
    lines = [
        "# ORB against SIFT",
        "",
        "Generated by `orb_trial.compare_detectors`. Conclusions are in `turns/38/results.md`.",
        "",
    ]
    lines += section_cost(data)
    lines += section_coverage(data)
    lines += section_agreement(merged)
    lines += section_pixels(merged, frames)
    lines += section_pins(data)
    lines += section_placements(data)
    lines += section_hard_stretch(data, frames)
    (OUT_DIR / "comparison.md").write_text("\n".join(lines))
    print(f"[compare] wrote {OUT_DIR / 'comparison.md'}", flush=True)
    if video:
        print(f"[compare] wrote {write_video(data, frames)}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--no-video", action="store_true")
    run(video=not parser.parse_args().no_video)


if __name__ == "__main__":
    main()
