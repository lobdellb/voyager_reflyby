# Database Heritage Analysis & Cleanup Plan

This document details the database tables, columns, and indexes present in `data/cache/voyager_cache.sqlite` that are no longer referenced in the pared-down codebase schema.

---

## 1. Heritage Database Objects (Not in Code)

The following tables, columns, and indexes exist in the live database but have been removed from `src/voyager_flyby/schema.py`.

### 1.1 Obsolete Tables
* **`temporal_offsets`**: Stores old pairwise displacement statistics.
* **`temporal_registration`**: Stores 1-step Normalised Cross Correlation template matches.
* **`temporal_registration_2step`**: Stores 2-step (N -> N+2) temporal matches.
* **`temporal_registration_backward`**: Stores backward consecutive template matches.
* **`image_histograms`**: (If present) Legacy histogram database.
* **`quality_baseline`**: (If present) Legacy quality evaluation database.

### 1.2 Obsolete Columns in `image_analysis` Table
The following columns are present in the table but are no longer defined in `IMAGE_ANALYSIS_COLUMNS`:
* **Centering**: `saturn_center_x`, `saturn_center_y`, `saturn_radius`, `dirty_centering`, `cog_x`, `cog_y`, `cog_std`, `dirty_cog`
* **Spring-mass**: `spring_center_x`, `spring_center_y`, `dirty_spring`
* **2D Synthesis**: `synth_center_x`, `synth_center_y`, `synth_radius`, `synth_ring_inclination`, `synth_ring_roll`, `synth_illum_azimuth`, `synth_illum_phase`, `synth_trunc_left`, `synth_trunc_right`, `synth_trunc_top`, `synth_trunc_bottom`, `dirty_synthesis`
* **3D Synthesis**: `synth3d_center_x`, `synth3d_center_y`, `synth3d_radius`, `synth3d_ring_inclination`, `synth3d_ring_roll`, `synth3d_illum_azimuth`, `synth3d_illum_phase`, `synth3d_trunc_left`, `synth3d_trunc_right`, `synth3d_trunc_top`, `synth3d_trunc_bottom`, `score_3d`, `dirty_synthesis_3d`

### 1.3 Obsolete Indexes
* **`sqlite_autoindex_temporal_offsets_1`**: Implicit index on unique key `pair_id` of the retired `temporal_offsets` table.

---

## 2. SQL Cleanup Script

Below are the SQL statements to completely drop the obsolete tables and clean up the `image_analysis` table columns. 

> [!NOTE]
> Since SQLite versions prior to 3.35.0 do not support `ALTER TABLE ... DROP COLUMN`, the safest way to remove columns is via a table-rebuild sequence. Both methods are provided below.

### Method A: Native SQLite Column Dropping (SQLite 3.35.0+)
If your SQLite shell supports direct column dropping, run:

```sql
-- 1. Drop Obsolete Tables
DROP TABLE IF EXISTS temporal_offsets;
DROP TABLE IF EXISTS temporal_registration;
DROP TABLE IF EXISTS temporal_registration_2step;
DROP TABLE IF EXISTS temporal_registration_backward;
DROP TABLE IF EXISTS image_histograms;
DROP TABLE IF EXISTS quality_baseline;

-- 2. Drop Retired Columns from image_analysis
ALTER TABLE image_analysis DROP COLUMN saturn_center_x;
ALTER TABLE image_analysis DROP COLUMN saturn_center_y;
ALTER TABLE image_analysis DROP COLUMN saturn_radius;
ALTER TABLE image_analysis DROP COLUMN dirty_centering;
ALTER TABLE image_analysis DROP COLUMN cog_x;
ALTER TABLE image_analysis DROP COLUMN cog_y;
ALTER TABLE image_analysis DROP COLUMN cog_std;
ALTER TABLE image_analysis DROP COLUMN dirty_cog;
ALTER TABLE image_analysis DROP COLUMN spring_center_x;
ALTER TABLE image_analysis DROP COLUMN spring_center_y;
ALTER TABLE image_analysis DROP COLUMN dirty_spring;
ALTER TABLE image_analysis DROP COLUMN synth_center_x;
ALTER TABLE image_analysis DROP COLUMN synth_center_y;
ALTER TABLE image_analysis DROP COLUMN synth_radius;
ALTER TABLE image_analysis DROP COLUMN synth_ring_inclination;
ALTER TABLE image_analysis DROP COLUMN synth_ring_roll;
ALTER TABLE image_analysis DROP COLUMN synth_illum_azimuth;
ALTER TABLE image_analysis DROP COLUMN synth_illum_phase;
ALTER TABLE image_analysis DROP COLUMN synth_trunc_left;
ALTER TABLE image_analysis DROP COLUMN synth_trunc_right;
ALTER TABLE image_analysis DROP COLUMN synth_trunc_top;
ALTER TABLE image_analysis DROP COLUMN synth_trunc_bottom;
ALTER TABLE image_analysis DROP COLUMN dirty_synthesis;
ALTER TABLE image_analysis DROP COLUMN synth3d_center_x;
ALTER TABLE image_analysis DROP COLUMN synth3d_center_y;
ALTER TABLE image_analysis DROP COLUMN synth3d_radius;
ALTER TABLE image_analysis DROP COLUMN synth3d_ring_inclination;
ALTER TABLE image_analysis DROP COLUMN synth3d_ring_roll;
ALTER TABLE image_analysis DROP COLUMN synth3d_illum_azimuth;
ALTER TABLE image_analysis DROP COLUMN synth3d_illum_phase;
ALTER TABLE image_analysis DROP COLUMN synth3d_trunc_left;
ALTER TABLE image_analysis DROP COLUMN synth3d_trunc_right;
ALTER TABLE image_analysis DROP COLUMN synth3d_trunc_top;
ALTER TABLE image_analysis DROP COLUMN synth3d_trunc_bottom;
ALTER TABLE image_analysis DROP COLUMN score_3d;
ALTER TABLE image_analysis DROP COLUMN dirty_synthesis_3d;
```

### Method B: Table Rebuild Migration (All SQLite Versions)
If your SQLite version does not support `DROP COLUMN`, run the following transaction to recreate and migrate the `image_analysis` table:

```sql
BEGIN TRANSACTION;

-- 1. Drop Obsolete Tables
DROP TABLE IF EXISTS temporal_offsets;
DROP TABLE IF EXISTS temporal_registration;
DROP TABLE IF EXISTS temporal_registration_2step;
DROP TABLE IF EXISTS temporal_registration_backward;
DROP TABLE IF EXISTS image_histograms;
DROP TABLE IF EXISTS quality_baseline;

-- 2. Rebuild image_analysis Keeping Core Columns
CREATE TABLE image_analysis_new (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    img_member TEXT UNIQUE,
    version INTEGER DEFAULT 0,
    flagged_bad INTEGER DEFAULT 0,
    display_frame_index INTEGER
);

-- Copy existing core data
INSERT INTO image_analysis_new (id, img_member, version, flagged_bad, display_frame_index)
SELECT id, img_member, version, flagged_bad, display_frame_index 
FROM image_analysis;

-- Swap tables
DROP TABLE image_analysis;
ALTER TABLE image_analysis_new RENAME TO image_analysis;

COMMIT;
```
