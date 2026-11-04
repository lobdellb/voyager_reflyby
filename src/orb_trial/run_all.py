"""Run the trial's steps in order, up to a chosen one. Finished work is skipped.

    uv run python -m orb_trial.run_all                 # everything
    uv run python -m orb_trial.run_all --upto links    # stop after a step
    uv run python -m orb_trial.run_all --only solve    # one step, assuming the earlier ones ran
    uv run python -m orb_trial.run_all --limit 200     # the first N frames only

For a small run use `ORB_TRIAL_ROOT=/some/dir`, so it cannot mix with the real results.
"""

from __future__ import annotations

import argparse
import importlib
import time

STEPS = {
    "features": "step1_features",
    "blemishes": "step2_blemishes",
    "links": "step3_links",
    "solve": "step4_solve",
    "evaluate": "step5_evaluate",
    "render": "step6_render",
    "report": "step7_report",
}


def run(upto: str | None = None, only: str | None = None, limit: int | None = None) -> None:
    names = list(STEPS)
    if only is not None:
        names = [only]
    elif upto is not None:
        names = names[: names.index(upto) + 1]
    for name in names:
        t0 = time.perf_counter()
        print(f"=== {name}", flush=True)
        importlib.import_module(f"orb_trial.{STEPS[name]}").run(limit=limit)
        print(f"=== {name} took {time.perf_counter() - t0:.0f}s", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--upto", choices=list(STEPS))
    parser.add_argument("--only", choices=list(STEPS))
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    run(args.upto, args.only, args.limit)


if __name__ == "__main__":
    main()
