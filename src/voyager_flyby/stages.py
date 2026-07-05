import sqlite3
import json
import datetime

class Stage:
    def __init__(self, name, display_name, predecessors, validator=None):
        self.name = name
        self.display_name = display_name
        self.predecessors = predecessors  # list of Stage names
        self._validator = validator

    def is_valid(self, db_path):
        if self._validator:
            return self._validator(db_path)
        return True

# --- Validators ---

def _validate_table_has_rows(db_path, query):
    conn = sqlite3.connect(db_path)
    try:
        count = conn.execute(query).fetchone()[0]
        return count > 0
    except sqlite3.OperationalError:
        return False
    finally:
        conn.close()

def validate_ingest(db_path):
    return _validate_table_has_rows(db_path, "SELECT count(*) FROM image_metadata")

def validate_flag_bad(db_path):
    # Just verifies image_analysis exists and has rows
    return _validate_table_has_rows(db_path, "SELECT count(*) FROM image_analysis")

def validate_fetch_geometry(db_path):
    return _validate_table_has_rows(db_path, "SELECT count(*) FROM image_geometry")

def validate_centering(db_path):
    return _validate_table_has_rows(db_path, "SELECT count(*) FROM image_analysis WHERE cog_x IS NOT NULL")

def validate_temporal_registration(db_path):
    return _validate_table_has_rows(db_path, "SELECT count(*) FROM temporal_offsets")

def validate_spring_stabilization(db_path):
    return _validate_table_has_rows(db_path, "SELECT count(*) FROM image_analysis WHERE spring_center_x IS NOT NULL")

def validate_synthesis(db_path):
    return _validate_table_has_rows(db_path, "SELECT count(*) FROM image_analysis WHERE synth_center_x IS NOT NULL")

def validate_synthesis3d(db_path):
    return _validate_table_has_rows(db_path, "SELECT count(*) FROM image_analysis WHERE synth3d_center_x IS NOT NULL")

# --- Registry ---

STAGES = {
    "ingest": Stage("ingest", "Ingestion", [], validate_ingest),
    "flag_bad": Stage("flag_bad", "Quality Control (Flag Bad Images)", ["ingest"], validate_flag_bad),
    "fetch_geometry": Stage("fetch_geometry", "Fetch OPUS & Horizons Geometry", ["ingest"], validate_fetch_geometry),
    "centering": Stage("centering", "Coarse Centering (COG & Hough)", ["flag_bad"], validate_centering),
    "temporal_registration": Stage("temporal_registration", "Temporal Registration", ["centering"], validate_temporal_registration),
    "spring_stabilization": Stage("spring_stabilization", "Spring Stabilization", ["temporal_registration"], validate_spring_stabilization),
    "synthesis": Stage("synthesis", "2D Analysis-by-Synthesis", ["spring_stabilization"], validate_synthesis),
    "synthesis3d": Stage("synthesis3d", "Decoupled 3D Analysis-by-Synthesis", ["spring_stabilization", "fetch_geometry"], validate_synthesis3d)
}

# --- Database Checkpoint Helpers ---

def mark_stage_complete(db_path, stage_name, params=None):
    """Mark a pipeline stage as successfully completed with the given parameters."""
    now = datetime.datetime.utcnow().isoformat() + "Z"
    params_str = json.dumps(params or {})
    conn = sqlite3.connect(db_path)
    try:
        with conn:
            conn.execute(
                "INSERT OR REPLACE INTO pipeline_checkpoints (stage_name, completed_at, parameters, status) "
                "VALUES (?, ?, ?, ?)",
                (stage_name, now, params_str, "SUCCESS")
            )
    finally:
        conn.close()

def is_stage_complete(db_path, stage_name, params=None):
    """Check if a pipeline stage is completed in the database and matches parameters."""
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            "SELECT completed_at, parameters, status FROM pipeline_checkpoints WHERE stage_name = ?",
            (stage_name,)
        ).fetchone()
        if not row or row[2] != "SUCCESS":
            return False
        
        if params is not None:
            existing_params = json.loads(row[1] or "{}")
            for k, v in params.items():
                if existing_params.get(k) != v:
                    return False
        return True
    except sqlite3.OperationalError:
        return False
    finally:
        conn.close()

BYPASS_DEPENDENCY_VERIFICATION = False

def verify_stage_dependencies(db_path, stage_name, params=None):
    """Raise error if predecessors of a stage have not successfully completed and validated."""
    if BYPASS_DEPENDENCY_VERIFICATION:
        return
    stage = STAGES.get(stage_name)
    if not stage:
        raise ValueError(f"Unknown stage: {stage_name}")
    
    for pred_name in stage.predecessors:
        pred_stage = STAGES[pred_name]
        if not is_stage_complete(db_path, pred_name):
            raise RuntimeError(
                f"Cannot run stage '{stage.display_name}': "
                f"predecessor stage '{pred_stage.display_name}' has not completed successfully. "
                f"Please run it first."
            )
        if not pred_stage.is_valid(db_path):
            raise RuntimeError(
                f"Cannot run stage '{stage.display_name}': "
                f"predecessor stage '{pred_stage.display_name}' is marked complete in checkpoints, "
                f"but its validation check failed (required data is missing/empty). "
                f"Please re-run '{pred_stage.display_name}'."
            )

def get_pipeline_status(db_path):
    """Return status dictionary of all registered pipeline stages."""
    status_list = []
    for stage_name, stage in STAGES.items():
        complete = is_stage_complete(db_path, stage_name)
        valid = stage.is_valid(db_path)
        
        # Self-healing auto-discovery: if the database state is already valid,
        # register the stage checkpoint automatically!
        if not complete and valid:
            try:
                mark_stage_complete(db_path, stage_name, {"auto_discovered": True})
                complete = True
            except Exception:
                pass
                
        status = "PENDING"
        if complete:
            status = "SUCCESS" if valid else "CORRUPT/MISSING"
        
        # Determine if it's runnable (all predecessors are SUCCESS and valid)
        runnable = True
        for pred_name in stage.predecessors:
            if not is_stage_complete(db_path, pred_name) or not STAGES[pred_name].is_valid(db_path):
                runnable = False
                break
                
        status_list.append({
            "name": stage_name,
            "display_name": stage.display_name,
            "status": status,
            "runnable": runnable and not complete,
            "predecessors": stage.predecessors
        })
    return status_list
