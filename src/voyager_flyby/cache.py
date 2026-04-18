import sqlite3
import json
from pathlib import Path

DB_PATH = Path("data/cache/voyager_cache.sqlite")
FILE_CACHE_DIR = Path("data/cache/images")

TARGET_FILTER_SQL = "( (START_TIME >= '1980-10-20' AND START_TIME < '1980-12-01' AND instrument_name LIKE '%WIDE ANGLE%') OR ((START_TIME < '1980-10-20' OR START_TIME >= '1980-12-01') AND instrument_name NOT LIKE '%WIDE ANGLE%') )"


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
    
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    # The processed_images table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS processed_images (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            archive TEXT,
            lbl_member TEXT,
            img_member TEXT UNIQUE,
            pickle_path TEXT,
            is_target BOOLEAN,
            lbl_data JSON,
            target_name TEXT,
            instrument_name TEXT
        )
    ''')
    
    # The image_histograms table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS image_histograms (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            img_member TEXT,
            region TEXT,
            histogram JSON,
            is_saturn_detected BOOLEAN
        )
    ''')
    
    # The quality_baseline table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS quality_baseline (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            baseline_data JSON
        )
    ''')
    conn.commit()
    conn.close()

def get_db_connection():
    """Returns a connection to the SQLite cache formatted cleanly."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def is_metadata_processed(img_member: str) -> bool:
    """Check if the metadata (LBL) for an image has already been processed."""
    conn = get_db_connection()
    c = conn.cursor()
    c.execute('SELECT id FROM processed_images WHERE img_member = ?', (img_member,))
    row = c.fetchone()
    conn.close()
    return row is not None

def get_wanted_images(archive: str) -> list[str]:
    """Returns a list of img_member strings that need their IMG files extracted."""
    conn = get_db_connection()
    c = conn.cursor()
    c.execute(f"SELECT img_member FROM processed_images WHERE archive = ? AND is_target = 1 AND {TARGET_FILTER_SQL} AND pickle_path IS NULL", (archive,))
    rows = c.fetchall()
    conn.close()
    return [r['img_member'] for r in rows]

def update_pickle_path(img_member: str, pickle_path: str):
    """Updates the database with the completed pickle path."""
    conn = get_db_connection()
    c = conn.cursor()
    c.execute('UPDATE processed_images SET pickle_path = ? WHERE img_member = ?', (pickle_path, img_member))
    conn.commit()
    conn.close()

def get_processed_images_count() -> int:
    """Returns total number of records in processed_images."""
    conn = get_db_connection()
    c = conn.cursor()
    c.execute('SELECT COUNT(*) FROM processed_images')
    count = c.fetchone()[0]
    conn.close()
    return count

def get_unique_archives() -> set[str]:
    """Returns a set of unique archive names already in the DB."""
    conn = get_db_connection()
    c = conn.cursor()
    c.execute('SELECT DISTINCT archive FROM processed_images')
    rows = c.fetchall()
    conn.close()
    return {r['archive'] for r in rows}

def has_missing_pickles() -> bool:
    """Returns True if any target images are missing a pickle path."""
    conn = get_db_connection()
    c = conn.cursor()
    c.execute(f"SELECT COUNT(*) FROM processed_images WHERE is_target = 1 AND {TARGET_FILTER_SQL} AND pickle_path IS NULL")
    count = c.fetchone()[0]
    conn.close()
    return count > 0

def update_flagged_bad_images(bad_image_filenames: list):
    """Flags matching images as bad in the database."""
    conn = get_db_connection()
    c = conn.cursor()
    
    # Ensure column exists
    c.execute("PRAGMA table_info(processed_images)")
    cols = {row['name'].lower() for row in c.fetchall()}
    if "flagged_bad" not in cols:
        c.execute("ALTER TABLE processed_images ADD COLUMN flagged_bad INTEGER DEFAULT 0")
        conn.commit()
        
    for filename in bad_image_filenames:
        like_pattern = f"%{filename}"
        c.execute("UPDATE processed_images SET flagged_bad = 1 WHERE img_member LIKE ?", (like_pattern,))
        
    conn.commit()
    conn.close()

def get_ordered_target_images():
    """Returns target image metadata ordered by START_TIME."""
    conn = get_db_connection()
    c = conn.cursor()
    # Note: START_TIME is extracted from PVL and stored as a column
    c.execute(f"SELECT * FROM processed_images WHERE is_target = 1 AND {TARGET_FILTER_SQL} AND (flagged_bad IS NULL OR flagged_bad = 0) ORDER BY START_TIME ASC")
    rows = c.fetchall()
    conn.close()
    return rows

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
    """
    Store the processed LBL metadata in SQLite.
    We dynamically ensure columns exist for flat_fields before inserting.
    """
    conn = get_db_connection()
    cursor = conn.cursor()

    # 1. Dynamically add missing columns for flat fields
    if flat_fields:
        # Strip out any keys from the PVL that conflict with our core schema headers
        core_columns = {"id", "archive", "lbl_member", "img_member", "pickle_path", "is_target", "lbl_data", "target_name", "instrument_name"}
        flat_fields = {k: v for k, v in flat_fields.items() if k.lower() not in core_columns}
        
        cursor.execute("PRAGMA table_info(processed_images)")
        existing_cols = {row['name'].lower() for row in cursor.fetchall()}
        
        for k in flat_fields.keys():
            if k.lower() not in existing_cols:
                cursor.execute(f"ALTER TABLE processed_images ADD COLUMN \"{k}\" TEXT")
                existing_cols.add(k.lower())
    
    # 2. Insert the row
    base_cols = ["archive", "lbl_member", "img_member", "is_target", "lbl_data", "target_name", "instrument_name"]
    vals = [archive, lbl_member, img_member, is_target, 
            json.dumps(lbl_data, cls=PVLJSONEncoder) if lbl_data else None,
            target_name, instrument_name]
    
    if flat_fields:
        cols = base_cols + [f"\"{k}\"" for k in flat_fields.keys()]
        vals = vals + [str(v) if v is not None else None for v in flat_fields.values()]
    else:
        cols = base_cols

    placeholders = ",".join(["?"] * len(cols))
    query = f"INSERT INTO processed_images ({','.join(cols)}) VALUES ({placeholders})"
    
    cursor.execute(query, tuple(vals))
    conn.commit()
    conn.close()

def update_image_analysis(img_member: str, x: float = None, y: float = None, r: float = None):
    """Updates analysis columns for a specific image."""
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # Update the row
    cursor.execute('''
        UPDATE processed_images 
        SET saturn_center_x = ?, saturn_center_y = ?, saturn_radius = ? 
        WHERE img_member = ?
    ''', (x, y, r, img_member))
    
    conn.commit()
    conn.close()

def get_unprocessed_centering_images():
    """Returns records for target images that haven't been analyzed for centering. Ensures columns exist first."""
    conn = get_db_connection()
    c = conn.cursor()
    
    # Check if columns exist and create if missing
    c.execute("PRAGMA table_info(processed_images)")
    cols = {row['name'].lower() for row in c.fetchall()}
    
    analysis_cols = {
        "saturn_center_x": "REAL",
        "saturn_center_y": "REAL",
        "saturn_radius": "REAL"
    }
    
    for col, ctype in analysis_cols.items():
        if col.lower() not in cols:
            c.execute(f"ALTER TABLE processed_images ADD COLUMN {col} {ctype}")
            
    conn.commit()
    
    c.execute("SELECT * FROM processed_images WHERE is_target = 1 AND pickle_path IS NOT NULL AND saturn_center_x IS NULL AND (flagged_bad IS NULL OR flagged_bad = 0)")
    rows = c.fetchall()
    conn.close()
    return rows

def update_revised_image_analysis(img_member: str, x: float = None, y: float = None, r: float = None):
    """Updates revised analysis columns for a specific image."""
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cursor.execute('''
        UPDATE processed_images 
        SET revised_saturn_center_x = ?, revised_saturn_center_y = ?, revised_saturn_radius = ? 
        WHERE img_member = ?
    ''', (x, y, r, img_member))
    
    conn.commit()
    conn.close()

def get_unprocessed_revised_centering_images():
    """Returns records for target images that haven't been analyzed with the revised constraints. Ensures columns exist first."""
    conn = get_db_connection()
    c = conn.cursor()
    
    # Check if columns exist and create if missing
    c.execute("PRAGMA table_info(processed_images)")
    cols = {row['name'].lower() for row in c.fetchall()}
    
    analysis_cols = {
        "revised_saturn_center_x": "REAL",
        "revised_saturn_center_y": "REAL",
        "revised_saturn_radius": "REAL"
    }
    
    for col, ctype in analysis_cols.items():
        if col.lower() not in cols:
            c.execute(f"ALTER TABLE processed_images ADD COLUMN {col} {ctype}")
            
    conn.commit()
    
    c.execute(f"SELECT * FROM processed_images WHERE is_target = 1 AND pickle_path IS NOT NULL AND {TARGET_FILTER_SQL} AND revised_saturn_center_x IS NULL AND (flagged_bad IS NULL OR flagged_bad = 0)")
    rows = c.fetchall()
    conn.close()
    return rows

def get_unprocessed_histogram_images():
    """Returns records for target images that haven't been analyzed for histograms."""
    conn = get_db_connection()
    c = conn.cursor()
    c.execute(f'''
        SELECT p.* 
        FROM processed_images p
        LEFT JOIN image_histograms h ON p.img_member = h.img_member
        WHERE p.is_target = 1 
          AND {TARGET_FILTER_SQL} 
          AND p.pickle_path IS NOT NULL 
          AND p.revised_saturn_center_x IS NOT NULL
          AND (p.flagged_bad IS NULL OR p.flagged_bad = 0)
          AND h.id IS NULL
    ''')
    rows = c.fetchall()
    conn.close()
    return rows

def insert_image_histograms(img_member: str, saturn_hist: list, not_saturn_hist: list, is_saturn_detected: bool):
    """Inserts the two histogram records for an image."""
    conn = get_db_connection()
    cursor = conn.cursor()
    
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

def get_unprocessed_normalization_images():
    """Returns records for target images that haven't had normalization parameters computed. Ensures columns exist first."""
    conn = get_db_connection()
    c = conn.cursor()
    
    # Check if columns exist and create if missing
    c.execute("PRAGMA table_info(processed_images)")
    cols = {row['name'].lower() for row in c.fetchall()}
    
    analysis_cols = {
        "norm_black_point": "REAL",
        "norm_white_point": "REAL",
        "norm_n_saturn": "INTEGER",
        "norm_n_bg": "INTEGER"
    }
    
    for col, ctype in analysis_cols.items():
        if col.lower() not in cols:
            c.execute(f"ALTER TABLE processed_images ADD COLUMN {col} {ctype}")
            
    conn.commit()
    
    # We require revised_saturn_center_x to exist and not be NULL
    # If the user stored -1 as "not found", we might still pull it here, and handle that in the pipeline
    c.execute(f"SELECT * FROM processed_images WHERE is_target = 1 AND pickle_path IS NOT NULL AND {TARGET_FILTER_SQL} AND revised_saturn_center_x IS NOT NULL AND norm_black_point IS NULL AND (flagged_bad IS NULL OR flagged_bad = 0)")
    rows = c.fetchall()
    conn.close()
    return rows

def update_normalization_parameters(img_member: str, black_point: float, white_point: float, n_saturn: int, n_bg: int):
    """Updates normalization columns for a specific image."""
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cursor.execute('''
        UPDATE processed_images 
        SET norm_black_point = ?, norm_white_point = ?, norm_n_saturn = ?, norm_n_bg = ? 
        WHERE img_member = ?
    ''', (black_point, white_point, n_saturn, n_bg, img_member))
    
    conn.commit()
    conn.close()

def get_unprocessed_quality_images():
    """Returns records for target images that haven't had quality metrics computed. Ensures columns exist first."""
    conn = get_db_connection()
    c = conn.cursor()
    
    c.execute("PRAGMA table_info(processed_images)")
    cols = {row['name'].lower() for row in c.fetchall()}
    
    quality_cols = {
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
        "quality_flaw_render_path": "TEXT"
    }
    
    for col, ctype in quality_cols.items():
        if col.lower() not in cols:
            c.execute(f"ALTER TABLE processed_images ADD COLUMN {col} {ctype}")
            
    conn.commit()
    
    c.execute(f"SELECT * FROM processed_images WHERE is_target = 1 AND pickle_path IS NOT NULL AND {TARGET_FILTER_SQL} AND quality_label IS NULL AND (flagged_bad IS NULL OR flagged_bad = 0)")
    rows = c.fetchall()
    conn.close()
    return rows

def update_quality_metrics(img_member: str, label: str, reasons: list, metrics: dict, render_path: str):
    """Updates quality metrics for a specific image."""
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cursor.execute('''
        UPDATE processed_images 
        SET quality_label = ?, quality_reasons = ?, quality_row_structure_z = ?, quality_row_jump_max = ?, 
            quality_row_jump_count = ?, quality_global_std = ?, quality_robust_range = ?, 
            quality_high_clip_frac = ?, quality_low_clip_frac = ?, quality_bright_frac = ?, 
            quality_background_bright_frac = ?, quality_saturn_robust_range = ?, quality_flaw_render_path = ?
        WHERE img_member = ?
    ''', (
        label,
        json.dumps(reasons),
        metrics.get("row_structure_z"),
        metrics.get("row_jump_max"),
        metrics.get("row_jump_count"),
        metrics.get("global_std"),
        metrics.get("robust_range"),
        metrics.get("high_clip_frac"),
        metrics.get("low_clip_frac"),
        metrics.get("bright_frac"),
        metrics.get("background_bright_frac"),
        metrics.get("saturn_robust_range"),
        str(render_path) if render_path else None,
        img_member
    ))
    
    conn.commit()
    conn.close()

def save_quality_baseline(baseline_data: dict):
    """Saves the calibration baseline rules."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM quality_baseline")
    cursor.execute("INSERT INTO quality_baseline (baseline_data) VALUES (?)", (json.dumps(baseline_data),))
    conn.commit()
    conn.close()

def get_quality_baseline():
    """Retrieves the latest calibration baseline rules."""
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


def get_temporal_centering_images():
    """Returns records for target images to be processed for temporal centering. Ensures columns exist first."""
    conn = get_db_connection()
    c = conn.cursor()
    
    # Check if columns exist and create if missing
    c.execute("PRAGMA table_info(processed_images)")
    cols = {row['name'].lower() for row in c.fetchall()}
    
    temporal_cols = {
        "temporal_center_x": "REAL",
        "temporal_center_y": "REAL",
        "temporal_dx": "REAL",
        "temporal_dy": "REAL",
        "temporal_score": "REAL",
        "temporal_accepted": "INTEGER"
    }
    
    for col, ctype in temporal_cols.items():
        if col.lower() not in cols:
            c.execute(f"ALTER TABLE processed_images ADD COLUMN {col} {ctype}")
            
    conn.commit()
    
    c.execute(f"SELECT * FROM processed_images WHERE is_target = 1 AND pickle_path IS NOT NULL AND {TARGET_FILTER_SQL} AND revised_saturn_center_x IS NOT NULL AND (flagged_bad IS NULL OR flagged_bad = 0) ORDER BY START_TIME ASC")
    rows = c.fetchall()
    conn.close()
    return rows

def update_temporal_centering(img_member: str, tx: float, ty: float, dx: float, dy: float, score: float, accepted: bool):
    """Updates temporal centering columns for a specific image."""
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cursor.execute('''
        UPDATE processed_images 
        SET temporal_center_x = ?, temporal_center_y = ?, temporal_dx = ?, temporal_dy = ?, temporal_score = ?, temporal_accepted = ?
        WHERE img_member = ?
    ''', (tx, ty, dx, dy, score, 1 if accepted else 0, img_member))
    
    conn.commit()
    conn.close()
