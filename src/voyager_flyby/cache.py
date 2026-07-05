import sqlite3
import json
from pathlib import Path

DB_PATH = Path("data/cache/voyager_cache.sqlite")
FILE_CACHE_DIR = Path("data/cache/images")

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
    a.flagged_bad,
    a.dirty_centering,
    a.display_frame_index,
    a.cog_x,
    a.cog_y,
    a.cog_std,
    a.spring_center_x,
    a.spring_center_y,
    a.synth_center_x,
    a.synth_center_y,
    a.synth_radius,
    a.synth_ring_inclination,
    a.synth_ring_roll,
    a.synth_illum_azimuth,
    a.synth_illum_phase,
    a.synth_trunc_left,
    a.synth_trunc_right,
    a.synth_trunc_top,
    a.synth_trunc_bottom,
    a.dirty_synthesis
"""


class PVLJSONEncoder(json.JSONEncoder):
    """Custom JSON encoder for PVL types if they are deeply nested."""
    def default(self, obj):
        try:
            return super().default(obj)
        except TypeError:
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

def mark_stage_dirty(stage: str, image: str = None):
    """Marks an image (or all images) as dirty for a given stage."""
    stage_to_column = {
        "analyze-centering": "dirty_centering",
        "cog-centering": "dirty_cog",
        "spring-stabilization": "dirty_spring",
        "synthesis": "dirty_synthesis",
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


def store_temporal_registration_results(results: list[dict]):
    """Bulk inserts/updates temporal registration records into database."""
    if not results:
        return
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # Using INSERT OR REPLACE to support updating/rerunning if parameters change
    query = """
        INSERT OR REPLACE INTO temporal_registration (
            frame_n_id, frame_n_plus_1_id, objective_name, dx, dy, score,
            second_best_score, score_gap, is_best_on_search_boundary,
            search_radius_x, search_radius_y, use_center_of_gravity_prior,
            roi_bounds, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """
    
    from datetime import datetime
    now_str = datetime.utcnow().isoformat()
    
    tuples = [
        (
            r["frame_n_id"],
            r["frame_n_plus_1_id"],
            r["objective_name"],
            r["dx"],
            r["dy"],
            r["score"],
            r["second_best_score"],
            r["score_gap"],
            r["is_best_on_search_boundary"],
            r["search_radius_x"],
            r["search_radius_y"],
            r["use_center_of_gravity_prior"],
            r["roi_bounds"],
            r.get("created_at", now_str)
        )
        for r in results
    ]
    
    try:
        cursor.executemany(query, tuples)
        conn.commit()
    finally:
        conn.close()


def has_temporal_registration(frame_n_id: str, frame_n_plus_1_id: str, objective_name: str) -> bool:
    """Returns True if a registration record already exists for the given frame pair and objective."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT 1 FROM temporal_registration
        WHERE frame_n_id = ? AND frame_n_plus_1_id = ? AND objective_name = ?
        """,
        (frame_n_id, frame_n_plus_1_id, objective_name)
    )
    row = cursor.fetchone()
    conn.close()
    return row is not None


def clear_temporal_registration():
    """Truncates/clears all records in temporal_registration."""
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("DELETE FROM temporal_registration")
        conn.commit()
    finally:
        conn.close()


def store_temporal_registration_2step_results(results: list[dict]):
    """Bulk inserts/updates temporal registration 2step records into database."""
    if not results:
        return
    conn = get_db_connection()
    cursor = conn.cursor()
    
    query = """
        INSERT OR REPLACE INTO temporal_registration_2step (
            frame_n_id, frame_n_plus_2_id, objective_name, dx, dy, score,
            second_best_score, score_gap, is_best_on_search_boundary,
            search_radius_x, search_radius_y, use_center_of_gravity_prior,
            roi_bounds, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """
    
    from datetime import datetime
    now_str = datetime.utcnow().isoformat()
    
    tuples = [
        (
            r["frame_n_id"],
            r["frame_n_plus_2_id"],
            r["objective_name"],
            r["dx"],
            r["dy"],
            r["score"],
            r["second_best_score"],
            r["score_gap"],
            r["is_best_on_search_boundary"],
            r["search_radius_x"],
            r["search_radius_y"],
            r["use_center_of_gravity_prior"],
            r["roi_bounds"],
            r.get("created_at", now_str)
        )
        for r in results
    ]
    
    try:
        cursor.executemany(query, tuples)
        conn.commit()
    finally:
        conn.close()


def clear_temporal_registration_2step():
    """Truncates/clears all records in temporal_registration_2step."""
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("DELETE FROM temporal_registration_2step")
        conn.commit()
    finally:
        conn.close()


def store_temporal_registration_backward_results(results: list[dict]):
    """Bulk inserts/updates temporal registration backward records into database."""
    if not results:
        return
    conn = get_db_connection()
    cursor = conn.cursor()
    
    query = """
        INSERT OR REPLACE INTO temporal_registration_backward (
            frame_n_id, frame_n_plus_1_id, objective_name, dx, dy, score,
            second_best_score, score_gap, is_best_on_search_boundary,
            search_radius_x, search_radius_y, use_center_of_gravity_prior,
            roi_bounds, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """
    
    from datetime import datetime
    now_str = datetime.utcnow().isoformat()
    
    tuples = [
        (
            r["frame_n_id"],
            r["frame_n_plus_1_id"],
            r["objective_name"],
            r["dx"],
            r["dy"],
            r["score"],
            r["second_best_score"],
            r["score_gap"],
            r["is_best_on_search_boundary"],
            r["search_radius_x"],
            r["search_radius_y"],
            r["use_center_of_gravity_prior"],
            r["roi_bounds"],
            r.get("created_at", now_str)
        )
        for r in results
    ]
    
    try:
        cursor.executemany(query, tuples)
        conn.commit()
    finally:
        conn.close()


def clear_temporal_registration_backward():
    """Truncates/clears all records in temporal_registration_backward."""
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("DELETE FROM temporal_registration_backward")
        conn.commit()
    finally:
        conn.close()


def update_synthesis_results(
    img_member: str,
    synth_center_x: float,
    synth_center_y: float,
    synth_radius: float,
    synth_ring_inclination: float,
    synth_ring_roll: float,
    synth_illum_azimuth: float,
    synth_illum_phase: float,
    synth_trunc_left: float,
    synth_trunc_right: float,
    synth_trunc_top: float,
    synth_trunc_bottom: float,
    dirty_synthesis: int = 0
):
    """Upserts the synthesis results for an image in the database."""
    conn = get_db_connection()
    cursor = conn.cursor()
    query = """
        INSERT INTO image_analysis (
            img_member, synth_center_x, synth_center_y, synth_radius, 
            synth_ring_inclination, synth_ring_roll, synth_illum_azimuth, 
            synth_illum_phase, synth_trunc_left, synth_trunc_right, 
            synth_trunc_top, synth_trunc_bottom, dirty_synthesis
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(img_member) DO UPDATE SET 
            synth_center_x = excluded.synth_center_x, 
            synth_center_y = excluded.synth_center_y, 
            synth_radius = excluded.synth_radius, 
            synth_ring_inclination = excluded.synth_ring_inclination, 
            synth_ring_roll = excluded.synth_ring_roll, 
            synth_illum_azimuth = excluded.synth_illum_azimuth, 
            synth_illum_phase = excluded.synth_illum_phase, 
            synth_trunc_left = excluded.synth_trunc_left, 
            synth_trunc_right = excluded.synth_trunc_right, 
            synth_trunc_top = excluded.synth_trunc_top, 
            synth_trunc_bottom = excluded.synth_trunc_bottom, 
            dirty_synthesis = excluded.dirty_synthesis
    """
    try:
        cursor.execute(
            query,
            (
                img_member,
                synth_center_x,
                synth_center_y,
                synth_radius,
                synth_ring_inclination,
                synth_ring_roll,
                synth_illum_azimuth,
                synth_illum_phase,
                synth_trunc_left,
                synth_trunc_right,
                synth_trunc_top,
                synth_trunc_bottom,
                dirty_synthesis
            )
        )
        conn.commit()
    finally:
        conn.close()



