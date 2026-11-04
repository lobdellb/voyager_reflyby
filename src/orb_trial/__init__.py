"""Off-to-the-side trial: ORB keypoints + a least-squares fit over all film frames.

Not a pipeline stage. It reads the pipeline's database (read-only) and image
pickles, and keeps everything it makes under `data/cache/orb_trial/`.
Why it exists and how to read its results: `turns/37/brief.md` and `plan.md`.

Read the files in this order; each is one step and can be run alone:

    config.py           every knob, and where things are stored
    frames.py           the frame list, the geometry, the image view detected on
    step1_features.py   ORB keypoints for each frame
    step2_blemishes.py  source pixels where keypoints recur (camera artifacts)
    step3_links.py      one measured shift per frame pair, kept even when it fails
    step4_solve.py      the least-squares fit
    step5_evaluate.py   hold-out pins, baselines, review queue
    step6_render.py     side-by-side videos and frame-to-frame correlation
    step7_report.py     report/summary.md, figures, contact sheets
    inspect_pair.py     a picture of the matches for any one pair
"""
