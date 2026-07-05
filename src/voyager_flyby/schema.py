import sqlite3

IMAGE_METADATA_COLUMNS = {
    "id": "INTEGER PRIMARY KEY AUTOINCREMENT",
    "archive": "TEXT",
    "lbl_member": "TEXT",
    "img_member": "TEXT UNIQUE",
    "pickle_path": "TEXT",
    "is_target": "BOOLEAN",
    "lbl_data": "JSON",
    "target_name": "TEXT",
    "instrument_name": "TEXT",
    # PVL Fields
    "pds_version_id": "TEXT",
    "record_type": "TEXT",
    "record_bytes": "TEXT",
    "file_records": "TEXT",
    "^vicar_header": "TEXT",
    "^image": "TEXT",
    "data_set_id": "TEXT",
    "product_id": "TEXT",
    "product_creation_time": "TEXT",
    "source_product_id": "TEXT",
    "product_type": "TEXT",
    "instrument_host_name": "TEXT",
    "instrument_host_id": "TEXT",
    "instrument_id": "TEXT",
    "mission_phase_name": "TEXT",
    "image_id": "TEXT",
    "image_number": "TEXT",
    "image_time": "TEXT",
    "earth_received_time": "TEXT",
    "scan_mode_id": "TEXT",
    "shutter_mode_id": "TEXT",
    "gain_mode_id": "TEXT",
    "edit_mode_id": "TEXT",
    "filter_name": "TEXT",
    "filter_number": "TEXT",
    "exposure_duration": "TEXT",
    "start_time": "TEXT",
    "stop_time": "TEXT",
    "spacecraft_clock_start_count": "TEXT",
    "spacecraft_clock_stop_count": "TEXT",
    "note": "TEXT",
    "description": "TEXT",
    "vicar_header_header_type": "TEXT",
    "vicar_header_bytes": "TEXT",
    "vicar_header_records": "TEXT",
    "vicar_header_interchange_format": "TEXT",
    "vicar_header_description": "TEXT",
    "image_lines": "TEXT",
    "image_line_samples": "TEXT",
    "image_sample_type": "TEXT",
    "image_sample_bits": "TEXT",
    "image_sample_display_direction": "TEXT",
    "image_line_display_direction": "TEXT",
    "image_horizontal_pixel_fov": "TEXT",
    "image_vertical_pixel_fov": "TEXT",
    "image_horizontal_fov": "TEXT",
    "image_vertical_fov": "TEXT",
    "image_reflectance_scaling_factor": "TEXT"
}

IMAGE_ANALYSIS_COLUMNS = {
    "id": "INTEGER PRIMARY KEY AUTOINCREMENT",
    "img_member": "TEXT UNIQUE",
    "version": "INTEGER DEFAULT 0",
    "saturn_center_x": "REAL",
    "saturn_center_y": "REAL",
    "saturn_radius": "REAL",
    "flagged_bad": "INTEGER DEFAULT 0",
    "dirty_centering": "INTEGER DEFAULT 0",
    "display_frame_index": "INTEGER",
    "cog_x": "REAL",
    "cog_y": "REAL",
    "cog_std": "REAL",
    "dirty_cog": "INTEGER DEFAULT 0",
    "spring_center_x": "REAL",
    "spring_center_y": "REAL",
    "dirty_spring": "INTEGER DEFAULT 0",
    "synth_center_x": "REAL",
    "synth_center_y": "REAL",
    "synth_radius": "REAL",
    "synth_ring_inclination": "REAL",
    "synth_ring_roll": "REAL",
    "synth_illum_azimuth": "REAL",
    "synth_illum_phase": "REAL",
    "synth_trunc_left": "REAL",
    "synth_trunc_right": "REAL",
    "synth_trunc_top": "REAL",
    "synth_trunc_bottom": "REAL",
    "dirty_synthesis": "INTEGER DEFAULT 0",
    "synth3d_center_x": "REAL",
    "synth3d_center_y": "REAL",
    "synth3d_radius": "REAL",
    "synth3d_ring_inclination": "REAL",
    "synth3d_ring_roll": "REAL",
    "synth3d_illum_azimuth": "REAL",
    "synth3d_illum_phase": "REAL",
    "synth3d_trunc_left": "REAL",
    "synth3d_trunc_right": "REAL",
    "synth3d_trunc_top": "REAL",
    "synth3d_trunc_bottom": "REAL",
    "score_3d": "REAL",
    "dirty_synthesis_3d": "INTEGER DEFAULT 0",
}

TEMPORAL_REGISTRATION_COLUMNS = {
    "id": "INTEGER PRIMARY KEY AUTOINCREMENT",
    "frame_n_id": "TEXT",
    "frame_n_plus_1_id": "TEXT",
    "objective_name": "TEXT",
    "dx": "INTEGER",
    "dy": "INTEGER",
    "score": "REAL",
    "second_best_score": "REAL",
    "score_gap": "REAL",
    "is_best_on_search_boundary": "INTEGER",
    "search_radius_x": "INTEGER",
    "search_radius_y": "INTEGER",
    "use_center_of_gravity_prior": "INTEGER",
    "roi_bounds": "TEXT",
    "created_at": "TEXT"
}

TEMPORAL_REGISTRATION_2STEP_COLUMNS = {
    "id": "INTEGER PRIMARY KEY AUTOINCREMENT",
    "frame_n_id": "TEXT",
    "frame_n_plus_2_id": "TEXT",
    "objective_name": "TEXT",
    "dx": "INTEGER",
    "dy": "INTEGER",
    "score": "REAL",
    "second_best_score": "REAL",
    "score_gap": "REAL",
    "is_best_on_search_boundary": "INTEGER",
    "search_radius_x": "INTEGER",
    "search_radius_y": "INTEGER",
    "use_center_of_gravity_prior": "INTEGER",
    "roi_bounds": "TEXT",
    "created_at": "TEXT"
}

IMAGES_COLUMNS = {
    "image_id": "INTEGER PRIMARY KEY",
    "file_path": "TEXT",
    "product_id": "TEXT",
    "opus_id": "TEXT",
    "observation_time_utc": "TEXT",
    "spacecraft": "TEXT",
    "instrument": "TEXT",
    "camera": "TEXT",
    "filter_name": "TEXT",
    "target_name": "TEXT",
    "raw_image_metadata": "JSON"
}

IMAGE_GEOMETRY_COLUMNS = {
    "id": "INTEGER PRIMARY KEY AUTOINCREMENT",
    "image_id": "INTEGER",
    "observation_time_utc": "TEXT",
    "geometry_source": "TEXT",
    "raw_geometry_metadata": "JSON",
    "phase_angle_deg": "REAL",
    "incidence_angle_deg": "REAL",
    "emission_angle_deg": "REAL",
    "ring_center_phase_angle_deg": "REAL",
    "ring_center_incidence_angle_deg": "REAL",
    "ring_center_emission_angle_deg": "REAL",
    "solar_ring_elevation_deg": "REAL",
    "observer_ring_elevation_deg": "REAL",
    "solar_ring_opening_angle_deg": "REAL",
    "observer_ring_opening_angle_deg": "REAL",
    "ring_pole_position_angle_deg": "REAL",
    "ring_pole_clock_angle_deg": "REAL",
    "ring_center_x_px": "REAL",
    "ring_center_y_px": "REAL",
    "ring_diameter_px": "REAL",
    "spacecraft_distance_km": "REAL",
    "ring_center_distance_km": "REAL",
    "resolution_km_per_px": "REAL",
    "spacecraft_saturn_radius_rs": "REAL",
    "spacecraft_saturn_longitude_deg": "REAL",
    "spacecraft_saturn_latitude_deg": "REAL",
}

PIPELINE_CHECKPOINTS_COLUMNS = {
    "stage_name": "TEXT PRIMARY KEY",
    "completed_at": "TEXT",
    "parameters": "JSON",
    "status": "TEXT"
}

TABLES = {
    "image_metadata": IMAGE_METADATA_COLUMNS,
    "image_analysis": IMAGE_ANALYSIS_COLUMNS,
    "temporal_registration": TEMPORAL_REGISTRATION_COLUMNS,
    "temporal_registration_2step": TEMPORAL_REGISTRATION_2STEP_COLUMNS,
    "temporal_registration_backward": TEMPORAL_REGISTRATION_COLUMNS,
    "images": IMAGES_COLUMNS,
    "image_geometry": IMAGE_GEOMETRY_COLUMNS,
    "pipeline_checkpoints": PIPELINE_CHECKPOINTS_COLUMNS,
}

# Tables that should be dropped if they exist (removed from the schema).
OBSOLETE_TABLES = {"image_histograms", "quality_baseline"}


def _table_exists(conn, name):
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone() is not None


def _rebuild_table(conn, table_name, columns):
    """Recreate a table keeping only the columns defined in `columns`.

    Used when the live schema has columns that have been removed from the
    definition — SQLite has no DROP COLUMN, so we CREATE/INSERT/DROP/RENAME.
    Runs inside the caller's transaction.
    """
    existing_cols = {
        row[1] for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    }
    kept = [col for col in columns if col in existing_cols]

    cols_def = ", ".join(f'"{col}" {dtype}' for col, dtype in columns.items())
    kept_sql = ", ".join(f'"{col}"' for col in kept)

    conn.execute(f'CREATE TABLE "{table_name}_new" ({cols_def})')
    conn.execute(
        f'INSERT INTO "{table_name}_new" ({kept_sql}) SELECT {kept_sql} FROM "{table_name}"'
    )
    conn.execute(f'DROP TABLE "{table_name}"')
    conn.execute(f'ALTER TABLE "{table_name}_new" RENAME TO "{table_name}"')


def sync_schema(db_path: str):
    """Synchronize the live database schema with the definitions above.

    - Drops obsolete tables (listed in OBSOLETE_TABLES).
    - Creates missing tables.
    - Removes columns that are no longer in the definition (via table rebuild).
    - Adds columns that are missing from an existing table.
    """
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = OFF")

    try:
        with conn:
            # Drop tables that have been removed from the schema
            for table in OBSOLETE_TABLES:
                if _table_exists(conn, table):
                    conn.execute(f'DROP TABLE "{table}"')

            for table_name, columns in TABLES.items():
                if not _table_exists(conn, table_name):
                    cols_def = ", ".join(f'"{col}" {dtype}' for col, dtype in columns.items())
                    conn.execute(f"CREATE TABLE {table_name} ({cols_def})")
                else:
                    existing_cols = {
                        row[1].lower()
                        for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()
                    }
                    desired_cols = {col.lower() for col in columns}

                    # Remove stale columns if any exist
                    if existing_cols - desired_cols:
                        _rebuild_table(conn, table_name, columns)
                        # Refresh existing_cols after rebuild
                        existing_cols = {col.lower() for col in columns}

                    # Add any missing columns
                    for col, dtype in columns.items():
                        if col.lower() not in existing_cols:
                            conn.execute(f'ALTER TABLE {table_name} ADD COLUMN "{col}" {dtype}')
    finally:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.close()
