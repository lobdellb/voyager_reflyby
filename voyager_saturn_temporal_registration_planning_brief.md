# Voyager Saturn Temporal Registration: Planning Brief for Coding Agent

## Purpose

Plan an implementation for a temporal-registration experiment over consecutive Voyager 1 Saturn images.

This is **not** the final stabilization stage. The goal is to estimate and store integer-pixel frame-to-frame offsets, then compare several objective functions to see which produces the most plausible and stable offsets.

The existing pipeline already has center-of-gravity / center-of-mass data for each frame. Treat that as an available input. Do not recompute it unless the codebase makes that unavoidable.

## Main Intent

For each consecutive image pair `(N, N+1)`:

1. Use the existing center-of-gravity data to coarsely align or locate Saturn.
2. Search a large integer-pixel window around the expected location.
3. Compute several candidate matching objectives.
4. Store the best offset for each objective.
5. Store diagnostics sufficient to compare the objective functions afterward.

We are **not compute constrained** for this first experiment. Prefer correctness, clarity, and diagnostic richness over premature optimization.

## Search Window

Use a large bounded exhaustive search window, initially:

```text
dx in [-200, +200]
dy in [-200, +200]
```

This is intentionally generous. The goal is to avoid missing the correct match because the center-of-gravity estimate was imperfect.

Make the search radius configurable:

```text
temporal_match_search_radius_x = 200
temporal_match_search_radius_y = 200
```

Do not do subpixel refinement.

All offsets should be integer-pixel offsets.

## Center-of-Gravity Prior

Add a configuration flag controlling whether the center-of-gravity estimate is used as a prior.

Suggested flag:

```text
use_center_of_gravity_prior = true
```

When enabled, the matching search should be centered around the expected offset implied by the existing center-of-gravity positions.

When disabled, search symmetrically around zero residual offset after whatever coarse centering the current pipeline already applies.

The plan should make the sign convention explicit. The stored `dx, dy` should mean:

```text
The integer-pixel offset to apply to frame N+1 to align it to frame N.
```

If NumPy image coordinates are used, clarify that positive `dy` usually means downward in array coordinates.

## Pixel Value Translation

Before constructing matching representations, translate each image so there are no negative pixel values.

For each image:

```text
image_nonnegative = image - min(image)
```

This maps an image whose values are roughly `(-x, +y)` into `(0, x + y)`.

This should happen before the objective-specific image transformations.

## Objective Functions to Implement

Implement and compare the following objective-function variants.

Each objective should produce its own best offset and score for every consecutive frame pair.

### 1. Z-Scored Intensity Image

This is the baseline.

For the relevant ROI or overlap region, compare z-scored intensity values using ZNCC.

The representation is:

```text
Z = (I - mean(I)) / (std(I) + epsilon)
```

Use zero-mean normalized cross-correlation as the similarity score.

This objective is intended to be robust to additive and multiplicative brightness changes.

### 2. Gradient Magnitude

Compute a gradient-magnitude representation and match that.

Suggested representation:

```text
Gx = horizontal image gradient
Gy = vertical image gradient
G = sqrt(Gx^2 + Gy^2)
Gz = (G - mean(G)) / (std(G) + epsilon)
```

Then use ZNCC over `Gz`.

This objective should emphasize Saturn's limb, ring edges, and major brightness boundaries rather than raw intensity.

### 3. Signed / Normalized Gradient Image

Implement a signed-gradient objective that preserves gradient direction.

Instead of collapsing gradients into magnitude only, compare normalized `Gx` and `Gy` channels.

Suggested score:

```text
score = ZNCC(Gx_ref, Gx_mov_shifted) + ZNCC(Gy_ref, Gy_mov_shifted)
```

or the average of the two.

Each gradient channel should be mean-centered and normalized safely.

This objective may be more discriminative than gradient magnitude because it preserves edge direction.

### 4. Soft Threshold / Soft Mask

Implement a soft “objectness” or “Saturnness” representation using a smooth threshold.

The goal is to create a soft mask of bright Saturn/ring structure without making a brittle binary threshold.

Suggested form:

```text
S = sigmoid((I - threshold) / softness)
```

where `threshold` and `softness` are configurable.

Reasonable first-pass threshold choices:

```text
threshold = percentile(I, 70)
softness = configurable, or a fraction of image std
```

Possible config:

```text
soft_threshold_percentile = 70
soft_threshold_softness_std_fraction = 0.25
```

Then compare soft masks using ZNCC or direct correlation.

Note: the user referred to this as “soft threshold softmax,” but the intended operation is probably a sigmoid-like soft threshold rather than a true softmax across pixels. If implementing a true softmax is easy as an additional variant, include it as an experiment, but do not make it the main version.

## Exhaustive Search

For each objective and each frame pair, exhaustively compute the score for every integer translation in the configured search window.

Do not use circular shifts.

Do not let padded blank pixels participate in the score.

For each candidate translation, compare only the valid overlapping region between the reference ROI and the shifted moving ROI.

Store the winning offset and diagnostics.

## Suggested Stored Results

Store one row per:

```text
frame pair × objective function
```

Suggested fields:

```text
frame_n_id
frame_n_plus_1_id
objective_name
dx
dy
score
second_best_score
score_gap
is_best_on_search_boundary
search_radius_x
search_radius_y
use_center_of_gravity_prior
roi_bounds
created_at
```

Useful `objective_name` values:

```text
zscore_intensity
gradient_magnitude
signed_gradient
soft_threshold_mask
```

If implementing true softmax as an extra variant:

```text
softmax_objectness
```

## Diagnostics to Plan For

The implementation should make it easy to compare objective functions afterward.

Recommended diagnostics:

```text
dx over time by objective
dy over time by objective
score over time by objective
score_gap over time by objective
boundary-hit flags by objective
disagreement between objectives
```

Also useful:

```text
frames where objectives strongly disagree
frames where best offset hits the search boundary
frames where score_gap is small
frames where scores are unusually low
```

A later review step can use these to decide which objective is most trustworthy.

## Non-Goals for This Plan

Do not implement these yet:

```text
subpixel refinement
frame-to-frame drift correction
global trajectory smoothing
rolling template update
final stabilized rendering
rotation estimation
scale estimation
deep learning
optical flow
```

Frame-to-frame drift may matter later, but the first goal is to observe whether the raw pairwise offsets are plausible.

## Planning Expectations

The coding agent should produce an implementation plan, not necessarily jump straight into code.

The plan should identify:

1. Where existing center-of-gravity data lives.
2. Where existing image loading and coarse-centering logic lives.
3. Where a new temporal-offset-estimation stage should fit in the pipeline.
4. How configuration should be represented.
5. How results should be stored.
6. How objective functions should be factored so new ones can be added easily.
7. What diagnostics should be generated immediately after running the stage.

## Preferred Architecture

Use a small set of separable functions/classes:

```text
prepare_matching_image(frame, config)
build_objective_representation(image, objective_name, config)
score_translation(reference_repr, moving_repr, dx, dy, objective_name)
estimate_best_offset(reference_repr, moving_repr, objective_name, config)
store_temporal_offset_results(results)
```

The objective-function implementations should be isolated from the pipeline orchestration so they can be changed independently.

## Acceptance Criteria for the Plan

The plan is acceptable if it describes how to:

1. Use existing center-of-gravity data as an input.
2. Optionally use center-of-gravity as a prior via a flag.
3. Translate image values to nonnegative values.
4. Search a configurable large window, defaulting to `+/- 200 px`.
5. Evaluate all integer translations in that window.
6. Compare at least these four objectives:
   - z-scored intensity
   - gradient magnitude
   - signed / normalized gradient
   - soft threshold / soft mask
7. Store offsets and diagnostics per frame pair and per objective.
8. Avoid subpixel refinement.
9. Avoid drift correction for now.
10. Keep the design easy to extend after diagnostic review.
