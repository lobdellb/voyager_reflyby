# Turn 44 — dwell stills grouped by run, with colour where possible

Delta after turn 43's survey of the dwell candidates (published as the "Dwell
Window Runs" page). The candidates come in runs of consecutive shots, and
several runs cycle through colour filters with the camera nearly still.

1. **Dwell photos grouped by run.** Produce a version of the dwell candidates
   where each run of consecutive shots lives in its own subdirectory, and the
   photos in it are named so they sort chronologically. Each frame keeps the
   five-stretch sheet `dwell-options` uses, so a stretch can still be chosen
   from it.
2. **Colour stills where possible.** Inside each run, composite the frames
   that make a colour set (aim nearly unchanged, at least an orange or green
   and a blue or violet, within the film's grouping window), with the colour
   film's own channel work and tone, and write them next to the run's frames.
3. **Review output only.** Nothing here changes the film yet. Bryce wants to
   see the colour versions first; he may then use them, contrast-enhance the
   grey stills instead, or both. Picking stills stays in
   `data/inputs/dwell_sequence.json`, which is unchanged.

**Out of scope:** putting colour stills into the film (it needs dwell entries
that name a group of frames), mosaics from the moving-camera runs, and any
contrast enhancement of the grey stills.
