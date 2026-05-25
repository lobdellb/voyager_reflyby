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
    "revised_saturn_center_x": "REAL",
    "revised_saturn_center_y": "REAL",
    "revised_saturn_radius": "REAL",
    "norm_black_point": "REAL",
    "norm_white_point": "REAL",
    "norm_n_saturn": "INTEGER",
    "norm_n_bg": "INTEGER",
    "quality_label": "TEXT",
    "quality_reasons": "JSON",
    "quality_row_structure_z": "REAL",
    "quality_row_jump_max": "REAL",
    "quality_row_jump_count": "INTEGER",
    "quality_global_std": "REAL",
    "quality_robust_range": "REAL",
    "quality_high_clip_frac": "REAL",
    "quality_low_clip_frac": "REAL",
    "quality_bright_frac": "REAL",
    "quality_background_bright_frac": "REAL",
    "quality_saturn_robust_range": "REAL",
    "quality_flaw_render_path": "TEXT",
    "flagged_bad": "INTEGER DEFAULT 0",
    "temporal_center_x": "REAL",
    "temporal_center_y": "REAL",
    "temporal_dx": "REAL",
    "temporal_dy": "REAL",
    "temporal_score": "REAL",
    "temporal_accepted": "INTEGER",
    "dirty_centering": "INTEGER DEFAULT 0",
    "dirty_centering_revised": "INTEGER DEFAULT 0",
    "dirty_histograms": "INTEGER DEFAULT 0",
    "dirty_normalization": "INTEGER DEFAULT 0",
    "dirty_temporal_stabilization": "INTEGER DEFAULT 0",
    "temporal_norm_black_point": "REAL",
    "temporal_norm_white_point": "REAL",
    "dirty_temporal_normalization": "INTEGER DEFAULT 0",
    "hough_circle_count": "INTEGER",
    "hough_radius_std": "REAL",
    "hough_location_std": "REAL",
    "display_frame_index": "INTEGER"
}

IMAGE_HISTOGRAMS_COLUMNS = {
    "id": "INTEGER PRIMARY KEY AUTOINCREMENT",
    "img_member": "TEXT",
    "region": "TEXT",
    "histogram": "JSON",
    "is_saturn_detected": "BOOLEAN"
}

QUALITY_BASELINE_COLUMNS = {
    "id": "INTEGER PRIMARY KEY AUTOINCREMENT",
    "created_at": "TIMESTAMP DEFAULT CURRENT_TIMESTAMP",
    "baseline_data": "JSON"
}

TABLES = {
    "image_metadata": IMAGE_METADATA_COLUMNS,
    "image_analysis": IMAGE_ANALYSIS_COLUMNS,
    "image_histograms": IMAGE_HISTOGRAMS_COLUMNS,
    "quality_baseline": QUALITY_BASELINE_COLUMNS
}

def sync_schema(db_path: str):
    """
    Synchronizes the database schema by creating missing tables or adding missing columns.
    This is non-destructive (will not drop columns).
    """
    conn = sqlite3.connect(db_path)
    c = conn.cursor()

    for table_name, columns in TABLES.items():
        # Check if table exists
        c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table_name,))
        if not c.fetchone():
            # Create table
            cols_def = ", ".join([f'"{col}" {dtype}' for col, dtype in columns.items()])
            c.execute(f"CREATE TABLE {table_name} ({cols_def})")
        else:
            # Check for missing columns
            c.execute(f"PRAGMA table_info({table_name})")
            existing_cols = {row[1].lower() for row in c.fetchall()}
            
            for col, dtype in columns.items():
                if col.lower() not in existing_cols:
                    # To be non-destructive, SQLite only supports ADD COLUMN for ALTER TABLE.
                    c.execute(f"ALTER TABLE {table_name} ADD COLUMN \"{col}\" {dtype}")
                    
    conn.commit()
    conn.close()
