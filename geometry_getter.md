# Voyager 1 Saturn Geometry Data Collector

## Goal

Build a small tool that creates a per-image geometry dataset for Voyager 1 Saturn encounter images.

For each image, collect and store the best available observation geometry metadata as a function of time.

The final output should be a table where each row is one image and the columns describe the image’s observation time, spacecraft/Saturn/ring/Sun geometry, and image-space ring geometry where available.

## Inputs

The tool should support these inputs:

1. **Image manifest**

The image manifest is sourced from the sqlite database which has all the images in it.



2. **OPUS metadata export**

A CSV or API response from OPUS containing Voyager 1 ISS Saturn observation metadata.

This is the primary source for per-image geometry.

3. **Optional Voyager 1 Saturn spacecraft trajectory table**

A time-series table giving Voyager 1 spacecraft position relative to Saturn, sampled over time.

This can be used to interpolate spacecraft radius/longitude/latitude onto each image timestamp.

## Output

Create a local database or equivalent structured dataset with two main tables.

### `images`

One row per image.

Functional fields:

```text
image_id
file_path
product_id
opus_id
observation_time_utc
spacecraft
instrument
camera
filter_name
target_name
raw_image_metadata
```

### `image_geometry`

One row per image.

Functional fields:

```text
image_id
observation_time_utc
geometry_source
raw_geometry_metadata

phase_angle_deg
incidence_angle_deg
emission_angle_deg

ring_center_phase_angle_deg
ring_center_incidence_angle_deg
ring_center_emission_angle_deg

solar_ring_elevation_deg
observer_ring_elevation_deg

solar_ring_opening_angle_deg
observer_ring_opening_angle_deg

ring_pole_position_angle_deg
ring_pole_clock_angle_deg

ring_center_x_px
ring_center_y_px
ring_diameter_px

spacecraft_distance_km
ring_center_distance_km
resolution_km_per_px

spacecraft_saturn_radius_rs
spacecraft_saturn_longitude_deg
spacecraft_saturn_latitude_deg
```

## Core Behavior

The tool should:

1. Load the image manifest.
2. Load OPUS metadata.
3. Match OPUS rows to local images.
4. Normalize useful OPUS geometry fields into the `image_geometry` table.
5. Preserve the raw OPUS row for each image.
6. Optionally load the Voyager 1 spacecraft trajectory table.
7. Interpolate spacecraft trajectory values onto image observation times.
8. Export a joined image + geometry table.
9. Produce summary statistics and missing-data reports.

## Matching Rules

Match OPUS rows to images using the best available identifier, in this order:

```text
opus_id
product_id
observation_time_utc + camera + filter_name + target_name
filename-derived product_id
```

Unmatched rows should be reported clearly.

## Normalization Rules

If a source provides min/max geometry fields, store the midpoint as the normalized value.

Example:

```text
phase_angle_deg = midpoint(phase_angle_min, phase_angle_max)
```

If only one value is available, use it.

If no value is available, leave the field null.

Always preserve raw source metadata so mappings can be audited later.

## Commands

Provide a small CLI with commands similar to:

```bash

voyager-geometry import-opus

voyager-geometry import-spacecraft-trajectory

voyager-geometry interpolate-spacecraft-trajectory

voyager-geometry summarize \
  --db data/voyager_geometry.sqlite
```

## Summary Report

The summary command should report:

```text
number of images
number of images with geometry
number of unmatched images
number of unmatched OPUS rows
time range of observations
missingness by geometry field
min / median / max for key geometry fields
```

Key fields to summarize:

```text
phase_angle_deg
observer_ring_opening_angle_deg
solar_ring_opening_angle_deg
observer_ring_elevation_deg
solar_ring_elevation_deg
ring_pole_position_angle_deg
ring_pole_clock_angle_deg
ring_diameter_px
spacecraft_distance_km
spacecraft_saturn_radius_rs
spacecraft_saturn_longitude_deg
spacecraft_saturn_latitude_deg
```

## Acceptance Criteria

The tool is complete when it can:

1. Ingest a local image manifest.
2. Ingest OPUS metadata.
3. Match geometry rows to images.
4. Store normalized geometry fields.
5. Preserve raw source metadata.
6. Interpolate spacecraft trajectory values if supplied.
7. Export one joined CSV with one row per image.
8. Produce a useful summary of coverage, missingness, and parameter ranges.
