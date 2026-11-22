"""Step 5: how right is the solve, and does it know when it is wrong?

* Hold-out pins: for each hand-pinned frame, the fold solve that did not see that pin
  is compared with the pin, alongside SPICE (`base`), `register`, and the solve that
  saw no pins at all. Pinned frames are mostly `register`'s failures, so this flatters
  any alternative to `register`; it answers "does it fix known failures".
* Review queue: frames ranked by how badly their links disagree. Where the held-out
  pins land in the queue tests whether the ranking finds real errors.
"""

from __future__ import annotations

import numpy as np

from orb_trial import config
from orb_trial import frames as fr
from orb_trial import step4_solve as solve
from orb_trial import trial_db as tdb


def review_score(n_good: np.ndarray, n_rejected: np.ndarray, max_residual: np.ndarray):
    """Higher means look at it sooner: rejected links against accepted links, with the
    worst residual as a small tie-break."""
    return (1.0 + n_rejected) / (1.0 + n_good) + 1e-4 * np.minimum(max_residual, 1000.0)


def ranks_descending(scores: np.ndarray) -> np.ndarray:
    """0 for the highest score."""
    order = np.argsort(-scores, kind="stable")
    ranks = np.empty(len(scores), dtype=int)
    ranks[order] = np.arange(len(scores))
    return ranks


def solution_arrays(conn, variant: str, n: int) -> dict[str, np.ndarray]:
    rows = conn.execute("SELECT * FROM solutions WHERE variant = ? ORDER BY idx", (variant,))
    rows = rows.fetchall()
    if len(rows) != n:
        raise SystemExit(f"variant {variant}: {len(rows)} rows for {n} frames; run the solve")
    return {
        "y": np.array([[r["y_row"], r["y_col"]] for r in rows]),
        "n_good": np.array([r["n_good_links"] for r in rows]),
        "n_rejected": np.array([r["n_rejected_links"] for r in rows]),
        "max_residual": np.array([r["max_residual_px"] for r in rows]),
    }


def queue_for(sol: dict[str, np.ndarray]) -> tuple[np.ndarray, np.ndarray]:
    scores = review_score(sol["n_good"], sol["n_rejected"], sol["max_residual"])
    return scores, ranks_descending(scores)


def register_y(frame: fr.Frame) -> np.ndarray:
    delta = np.array(frame.register_delta or (0.0, 0.0))
    return fr.to_rotated(delta, frame.base.rotation_deg)


def run(limit: int | None = None) -> None:
    conn = tdb.connect()
    frames = fr.load_frames(limit=limit)
    n = len(frames)
    pins = solve.pin_targets(frames)
    folds = solve.fold_of(list(pins))
    no_pins = solution_arrays(conn, "no_pins", n)
    fold_solutions = {k: solution_arrays(conn, f"fold_{k}", n) for k in range(config.N_FOLDS)}
    fold_ranks = {k: queue_for(s)[1] for k, s in fold_solutions.items()}

    conn.execute("DELETE FROM pin_eval")
    for idx, target in pins.items():
        frame = frames[idx]
        k = folds[idx]
        held = fold_solutions[k]
        special = abs(frame.pin.rotation_delta_deg) > 0.01 or abs(frame.pin.scale_factor - 1) > 1e-3
        conn.execute(
            "INSERT INTO pin_eval VALUES (?,?,?,?,?,?,?,?,?)",
            (
                idx,
                k,
                float(np.linalg.norm(target)),
                float(np.linalg.norm(register_y(frame) - target)),
                float(np.linalg.norm(no_pins["y"][idx] - target)),
                float(np.linalg.norm(held["y"][idx] - target)),
                int(held["n_good"][idx]),
                float(100.0 * fold_ranks[k][idx] / n),
                int(special),
            ),
        )

    conn.execute("DELETE FROM review_queue")
    for variant in ("no_pins", "all_pins"):
        scores, ranks = queue_for(solution_arrays(conn, variant, n))
        conn.executemany(
            "INSERT INTO review_queue VALUES (?,?,?,?)",
            [(variant, i, float(scores[i]), int(ranks[i])) for i in range(n)],
        )
    conn.commit()
    errors = np.array([r["err_orb_held_out"] for r in conn.execute("SELECT * FROM pin_eval")])
    if len(errors):
        print(
            f"[evaluate] {len(errors)} pins, held-out median error {np.median(errors):.1f} px",
            flush=True,
        )


if __name__ == "__main__":
    run()
