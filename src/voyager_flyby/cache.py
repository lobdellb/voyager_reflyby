import sqlite3
import json
from pathlib import Path

DB_PATH = Path("data/cache/voyager_cache.sqlite")
FILE_CACHE_DIR = Path("data/cache/images")

# Always assume TARGET_FILTER_SQL refers to column in m (image_metadata)
TARGET_FILTER_SQL = "( (m.START_TIME >= '1980-10-20' AND m.START_TIME < '1980-12-01' AND m.instrument_name LIKE '%WIDE ANGLE%') OR ((m.START_TIME < '1980-10-20' OR m.START_TIME >= '1980-12-01') AND m.instrument_name NOT LIKE '%WIDE ANGLE%') )"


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

def is_metadata_processed(img_member: str) -> bool:
    """Check if the metadata (LBL) for an image has already been processed."""
    conn = get_db_connection()
    c = conn.cursor()
    c.execute('SELECT id FROM image_metadata WHERE img_member = ?', (img_member,))
    row = c.fetchone()
    conn.close()
    return row is not None

def get_wanted_images(archive: str) -> list[str]:
    """Returns a list of img_member strings that need their IMG files extracted."""
    conn = get_db_connection()
    c = conn.cursor()
    c.execute(f"SELECT img_member FROM image_metadata m WHERE m.archive = ? AND m.is_target = 1 AND {TARGET_FILTER_SQL} AND m.pickle_path IS NULL", (archive,))
    rows = c.fetchall()
    conn.close()
    return [r['img_member'] for r in rows]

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

def has_missing_pickles() -> bool:
    """Returns True if any target images are missing a pickle path."""
    conn = get_db_connection()
    c = conn.cursor()
    c.execute(f"SELECT COUNT(*) FROM image_metadata m WHERE m.is_target = 1 AND {TARGET_FILTER_SQL} AND m.pickle_path IS NULL")
    count = c.fetchone()[0]
    conn.close()
    return count > 0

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

def get_ordered_target_images():
    """Returns target image metadata ordered by START_TIME."""
    conn = get_db_connection()
    c = conn.cursor()
    c.execute(f"SELECT m.*, a.* FROM image_metadata m LEFT JOIN image_analysis a USING(img_member) WHERE m.is_target = 1 AND {TARGET_FILTER_SQL} AND (a.flagged_bad IS NULL OR a.flagged_bad = 0) ORDER BY m.START_TIME ASC")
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

def update_image_analysis(img_member: str, x: float = None, y: float = None, r: float = None):
    """Updates analysis columns for a specific image using an Upsert to preserve previous values."""
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cursor.execute('''
        INSERT INTO image_analysis (img_member, saturn_center_x, saturn_center_y, saturn_radius)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(img_member) DO UPDATE SET 
            saturn_center_x=excluded.saturn_center_x,
            saturn_center_y=excluded.saturn_center_y,
            saturn_radius=excluded.saturn_radius
    ''', (img_member, x, y, r))
    
    conn.commit()
    conn.close()

def get_unprocessed_centering_images():
    """Returns records for target images that haven't been analyzed for centering."""
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT m.*, a.* FROM image_metadata m LEFT JOIN image_analysis a USING(img_member) WHERE m.is_target = 1 AND m.pickle_path IS NOT NULL AND a.saturn_center_x IS NULL AND (a.flagged_bad IS NULL OR a.flagged_bad = 0)")
    rows = c.fetchall()
    conn.close()
    return rows

def update_revised_image_analysis(img_member: str, x: float = None, y: float = None, r: float = None):
    """Updates revised analysis columns for a specific image."""
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cursor.execute('''
        INSERT INTO image_analysis (img_member, revised_saturn_center_x, revised_saturn_center_y, revised_saturn_radius)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(img_member) DO UPDATE SET 
            revised_saturn_center_x=excluded.revised_saturn_center_x,
            revised_saturn_center_y=excluded.revised_saturn_center_y,
            revised_saturn_radius=excluded.revised_saturn_radius
    ''', (img_member, x, y, r))
    
    conn.commit()
    conn.close()

def get_unprocessed_revised_centering_images():
    """Returns records for target images that haven't been analyzed with the revised constraints."""
    conn = get_db_connection()
    c = conn.cursor()
    c.execute(f"SELECT m.*, a.* FROM image_metadata m LEFT JOIN image_analysis a USING(img_member) WHERE m.is_target = 1 AND m.pickle_path IS NOT NULL AND {TARGET_FILTER_SQL} AND a.revised_saturn_center_x IS NULL AND (a.flagged_bad IS NULL OR a.flagged_bad = 0)")
    rows = c.fetchall()
    conn.close()
    return rows

def get_unprocessed_histogram_images():
    """Returns records for target images that haven't been analyzed for histograms."""
    conn = get_db_connection()
    c = conn.cursor()
    c.execute(f'''
        SELECT m.*, a.* 
        FROM image_metadata m
        LEFT JOIN image_analysis a USING(img_member)
        LEFT JOIN image_histograms h ON m.img_member = h.img_member
        WHERE m.is_target = 1 
          AND {TARGET_FILTER_SQL} 
          AND m.pickle_path IS NOT NULL 
          AND a.revised_saturn_center_x IS NOT NULL
          AND (a.flagged_bad IS NULL OR a.flagged_bad = 0)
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
    """Returns records for target images that haven't had normalization parameters computed."""
    conn = get_db_connection()
    c = conn.cursor()
    c.execute(f"SELECT m.*, a.* FROM image_metadata m LEFT JOIN image_analysis a USING(img_member) WHERE m.is_target = 1 AND m.pickle_path IS NOT NULL AND {TARGET_FILTER_SQL} AND a.revised_saturn_center_x IS NOT NULL AND a.norm_black_point IS NULL AND (a.flagged_bad IS NULL OR a.flagged_bad = 0)")
    rows = c.fetchall()
    conn.close()
    return rows

def update_normalization_parameters(img_member: str, black_point: float, white_point: float, n_saturn: int, n_bg: int):
    """Updates normalization columns for a specific image."""
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cursor.execute('''
        INSERT INTO image_analysis (img_member, norm_black_point, norm_white_point, norm_n_saturn, norm_n_bg)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(img_member) DO UPDATE SET 
            norm_black_point=excluded.norm_black_point,
            norm_white_point=excluded.norm_white_point,
            norm_n_saturn=excluded.norm_n_saturn,
            norm_n_bg=excluded.norm_n_bg
    ''', (img_member, black_point, white_point, n_saturn, n_bg))
    
    conn.commit()
    conn.close()

def get_unprocessed_quality_images():
    """Returns records for target images that haven't had quality metrics computed."""
    conn = get_db_connection()
    c = conn.cursor()
    c.execute(f"SELECT m.*, a.* FROM image_metadata m LEFT JOIN image_analysis a USING(img_member) WHERE m.is_target = 1 AND m.pickle_path IS NOT NULL AND {TARGET_FILTER_SQL} AND a.quality_label IS NULL AND (a.flagged_bad IS NULL OR a.flagged_bad = 0)")
    rows = c.fetchall()
    conn.close()
    return rows

def update_quality_metrics(img_member: str, label: str, reasons: list, metrics: dict, render_path: str):
    """Updates quality metrics for a specific image."""
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cursor.execute('''
        INSERT INTO image_analysis (
            img_member, quality_label, quality_reasons, quality_row_structure_z,
            quality_row_jump_max, quality_row_jump_count, quality_global_std, quality_robust_range,
            quality_high_clip_frac, quality_low_clip_frac, quality_bright_frac,
            quality_background_bright_frac, quality_saturn_robust_range, quality_flaw_render_path
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(img_member) DO UPDATE SET 
            quality_label=excluded.quality_label,
            quality_reasons=excluded.quality_reasons,
            quality_row_structure_z=excluded.quality_row_structure_z,
            quality_row_jump_max=excluded.quality_row_jump_max,
            quality_row_jump_count=excluded.quality_row_jump_count,
            quality_global_std=excluded.quality_global_std,
            quality_robust_range=excluded.quality_robust_range,
            quality_high_clip_frac=excluded.quality_high_clip_frac,
            quality_low_clip_frac=excluded.quality_low_clip_frac,
            quality_bright_frac=excluded.quality_bright_frac,
            quality_background_bright_frac=excluded.quality_background_bright_frac,
            quality_saturn_robust_range=excluded.quality_saturn_robust_range,
            quality_flaw_render_path=excluded.quality_flaw_render_path
    ''', (
        img_member,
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
        str(render_path) if render_path else None
    ))
    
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


def get_temporal_centering_images():
    """Returns records for target images to be processed for temporal centering."""
    conn = get_db_connection()
    c = conn.cursor()
    c.execute(f"SELECT m.*, a.* FROM image_metadata m LEFT JOIN image_analysis a USING(img_member) WHERE m.is_target = 1 AND m.pickle_path IS NOT NULL AND {TARGET_FILTER_SQL} AND a.revised_saturn_center_x IS NOT NULL AND (a.flagged_bad IS NULL OR a.flagged_bad = 0) ORDER BY m.START_TIME ASC")
    rows = c.fetchall()
    conn.close()
    return rows

def update_temporal_centering(img_member: str, tx: float, ty: float, dx: float, dy: float, score: float, accepted: bool):
    """Updates temporal centering columns for a specific image."""
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cursor.execute('''
        INSERT INTO image_analysis (img_member, temporal_center_x, temporal_center_y, temporal_dx, temporal_dy, temporal_score, temporal_accepted)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(img_member) DO UPDATE SET 
            temporal_center_x=excluded.temporal_center_x,
            temporal_center_y=excluded.temporal_center_y,
            temporal_dx=excluded.temporal_dx,
            temporal_dy=excluded.temporal_dy,
            temporal_score=excluded.temporal_score,
            temporal_accepted=excluded.temporal_accepted
    ''', (img_member, tx, ty, dx, dy, score, 1 if accepted else 0))
    
    conn.commit()
    conn.close()
