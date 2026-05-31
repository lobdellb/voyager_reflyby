import sqlite3
import json
from pathlib import Path

DB_PATH = Path("data/cache/voyager_cache.sqlite")
FILE_CACHE_DIR = Path("data/cache/images")

# Explicit column list to avoid silent name collisions between image_metadata and image_analysis
# (both have 'id' and 'img_member'). All callers that rely on the default select get this list.
_DEFAULT_SELECT = """
    m.id AS metadata_id,
    m.img_member,
    m.archive,
    m.lbl_member,
    m.pickle_path,
    m.is_target,
    m.target_name,
    m.instrument_name,
    m.START_TIME,
    m.stop_time,
    m.image_id,
    m.image_number,
    m.filter_name,
    m.filter_number,
    m.exposure_duration,
    m.scan_mode_id,
    m.gain_mode_id,
    m.image_lines,
    m.image_line_samples,
    a.id AS analysis_id,
    a.saturn_center_x,
    a.saturn_center_y,
    a.saturn_radius,
    a.revised_saturn_center_x,
    a.revised_saturn_center_y,
    a.revised_saturn_radius,
    a.norm_black_point,
    a.norm_white_point,
    a.norm_n_saturn,
    a.norm_n_bg,
    a.temporal_center_x,
    a.temporal_center_y,
    a.temporal_dx,
    a.temporal_dy,
    a.temporal_score,
    a.temporal_accepted,
    a.flagged_bad,
    a.dirty_centering,
    a.dirty_centering_revised,
    a.dirty_histograms,
    a.dirty_normalization,
    a.dirty_temporal_stabilization,
    a.temporal_norm_black_point,
    a.temporal_norm_white_point,
    a.dirty_temporal_normalization,
    a.hough_circle_count,
    a.hough_radius_std,
    a.hough_location_std,
    a.display_frame_index,
    a.quality_label,
    a.quality_reasons
"""


class PVLJSONEncoder(json.JSONEncoder):
    """Custom JSON encoder for PVL types if they are deeply nested."""
    def default(self, obj):
        try:
            return super().default(obj)
        except TypeError:
            # Fallback to string representation for pvl units/sets/etc
            return str(obj)

def init_cache():
    """Initializes the cache directories and SQLite schema."""
    FILE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    
    from voyager_flyby.schema import sync_schema
    sync_schema(str(DB_PATH))

def get_db_connection():
    """Returns a connection to the SQLite cache formatted cleanly."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def get_images(where_clause: str, params: tuple = (), joins: str = "LEFT JOIN image_analysis a USING(img_member)", order_by: str = "", select: str = _DEFAULT_SELECT):
    """Generic function to retrieve images based on a filter."""
    conn = get_db_connection()
    c = conn.cursor()
    query = f"SELECT {select} FROM image_metadata m {joins} WHERE {where_clause} {order_by}"
    c.execute(query, params)
    rows = c.fetchall()
    conn.close()
    return rows

def is_metadata_processed(img_member: str) -> bool:
    """Check if the metadata (LBL) for an image has already been processed."""
    conn = get_db_connection()
    c = conn.cursor()
    c.execute('SELECT id FROM image_metadata WHERE img_member = ?', (img_member,))
    row = c.fetchone()
    conn.close()
    return row is not None

def update_pickle_path(img_member: str, pickle_path: str):
    """Updates the database with the completed pickle path."""
    conn = get_db_connection()
    c = conn.cursor()
    c.execute('UPDATE image_metadata SET pickle_path = ? WHERE img_member = ?', (pickle_path, img_member))
    conn.commit()
    conn.close()

def get_processed_images_count() -> int:
    """Returns total number of records in image_metadata."""
    conn = get_db_connection()
    c = conn.cursor()
    c.execute('SELECT COUNT(*) FROM image_metadata')
    count = c.fetchone()[0]
    conn.close()
    return count

def get_unique_archives() -> set[str]:
    """Returns a set of unique archive names already in the DB."""
    conn = get_db_connection()
    c = conn.cursor()
    c.execute('SELECT DISTINCT archive FROM image_metadata')
    rows = c.fetchall()
    conn.close()
    return {r['archive'] for r in rows}

def update_flagged_bad_images(bad_image_filenames: list):
    """Flags matching images as bad in the database via an upsert to image_analysis."""
    conn = get_db_connection()
    c = conn.cursor()
    
    for filename in bad_image_filenames:
        like_pattern = f"%{filename}"
        c.execute('''
            INSERT INTO image_analysis (img_member, flagged_bad)
            SELECT img_member, 1 FROM image_metadata WHERE img_member LIKE ?
            ON CONFLICT(img_member) DO UPDATE SET flagged_bad = 1
        ''', (like_pattern,))
        
    conn.commit()
    conn.close()

def record_metadata(
    archive: str,
    lbl_member: str,
    img_member: str,
    is_target: bool,
    target_name: str = None,
    instrument_name: str = None,
    lbl_data: dict = None,
    flat_fields: dict = None
):
    from voyager_flyby.schema import IMAGE_METADATA_COLUMNS
    conn = get_db_connection()
    cursor = conn.cursor()

    base_cols = ["archive", "lbl_member", "img_member", "is_target", "lbl_data", "target_name", "instrument_name"]
    vals = [archive, lbl_member, img_member, is_target, 
            json.dumps(lbl_data, cls=PVLJSONEncoder) if lbl_data else None,
            target_name, instrument_name]
            
    cols = base_cols.copy()
    
    if flat_fields:
        known_schema_cols = {k.lower() for k in IMAGE_METADATA_COLUMNS.keys()}
        base_cols_lower = {c.lower() for c in base_cols}
        for k, v in flat_fields.items():
            if k.lower() not in base_cols_lower and k.lower() in known_schema_cols:
                cols.append(f'"{k}"')
                vals.append(str(v) if v is not None else None)

    placeholders = ",".join(["?"] * len(cols))
    query = f"INSERT INTO image_metadata ({','.join(cols)}) VALUES ({placeholders})"
    
    cursor.execute(query, tuple(vals))
    conn.commit()
    conn.close()

def update_image_analysis_fields(img_member: str, **kwargs):
    """Generic upsert for any columns in image_analysis."""
    if not kwargs:
        return
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cols = list(kwargs.keys())
    vals = list(kwargs.values())
    
    insert_cols = ["img_member"] + cols
    placeholders = ["?"] * len(insert_cols)
    insert_vals = [img_member] + vals
    
    update_statements = [f"{col}=excluded.{col}" for col in cols]
    
    query = f'''
        INSERT INTO image_analysis ({", ".join(insert_cols)})
        VALUES ({", ".join(placeholders)})
        ON CONFLICT(img_member) DO UPDATE SET 
            {", ".join(update_statements)}
    '''
    
    cursor.execute(query, tuple(insert_vals))
    conn.commit()
    conn.close()

def insert_image_histograms(img_member: str, saturn_hist: list, not_saturn_hist: list, is_saturn_detected: bool):
    """Replaces the two histogram records for an image."""
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute('DELETE FROM image_histograms WHERE img_member = ?', (img_member,))
    cursor.execute('''
        INSERT INTO image_histograms (img_member, region, histogram, is_saturn_detected)
        VALUES (?, ?, ?, ?)
    ''', (img_member, 'saturn', json.dumps(saturn_hist), is_saturn_detected))
    cursor.execute('''
        INSERT INTO image_histograms (img_member, region, histogram, is_saturn_detected)
        VALUES (?, ?, ?, ?)
    ''', (img_member, 'not_saturn', json.dumps(not_saturn_hist), is_saturn_detected))

    conn.commit()
    conn.close()

def save_quality_baseline(baseline_data: dict):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM quality_baseline")
    cursor.execute("INSERT INTO quality_baseline (baseline_data) VALUES (?)", (json.dumps(baseline_data),))
    conn.commit()
    conn.close()

def get_quality_baseline():
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='quality_baseline'")
    if not c.fetchone():
        conn.close()
        return None
        
    c.execute("SELECT baseline_data FROM quality_baseline ORDER BY id DESC LIMIT 1")
    row = c.fetchone()
    conn.close()
    return json.loads(row['baseline_data']) if row else None

def mark_stage_dirty(stage: str, image: str = None):
    """
    Explicitly marks an image (or all images) as dirty for a given stage by setting 
    the appropriate dirty flag in the image_analysis table.
    """
    stage_to_column = {
        "analyze-centering": "dirty_centering",
        "analyze-centering-revised": "dirty_centering_revised",
        "analyze-histograms": "dirty_histograms",
        "analyze-normalization": "dirty_normalization",
        "analyze-temporal-stabilization": "dirty_temporal_stabilization",
        "analyze-temporal-normalization": "dirty_temporal_normalization",
    }
    
    if stage not in stage_to_column:
        raise ValueError(f"Unknown stage '{stage}'. Valid stages are: {list(stage_to_column.keys())}")
        
    col = stage_to_column[stage]
    conn = get_db_connection()
    cursor = conn.cursor()
    
    try:
        if image:
            cursor.execute(f"UPDATE image_analysis SET {col} = 1 WHERE img_member = ?", (image,))
        else:
            cursor.execute(f"UPDATE image_analysis SET {col} = 1")
        conn.commit()
    finally:
        conn.close()
