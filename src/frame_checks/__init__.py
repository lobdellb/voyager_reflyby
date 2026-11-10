"""Off-to-the-side checks on the ORB trial's placements (`turns/39/`).

Not a pipeline stage. It reads the pipeline database (read-only), the image pickles and the
ORB trial's results, and writes only under `data/cache/frame_checks/`.

Read in this order; each file can be run alone:

    config.py        every knob, and where things are stored
    solving.py       the ORB solve at any minimum-inlier setting, in memory, as placements
    rendering.py     film-style brightness, dwell stills, and the colour overlay
    inlier_video.py  one side-by-side video: minimum inliers 8 vs 5
    prep_video.py    one side-by-side video: the plain trial vs the denoised one
    register_vs_orb_video.py  one side-by-side video: the film as `register` placed it vs
                     the pipeline's rotation fix and ORB solve (turn 40)
    dense_matches.py every frame against many neighbours: keypoint matches, shifts, rotations
    rotation.py      measure rotation errors, solve for them, re-measure links with them fixed
    rotation_review.py  the rotation plot, stacked images and episode video
    indicators.py    the five miss indicators, per frame
    planted.py       plant known errors and see which indicators notice
    gallery.py       overlay stills and a browsable page with labels
    report.py        summary.md: the numbers behind everything above
    run_all.py       everything, in order, skipping finished work
"""
