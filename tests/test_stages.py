import sqlite3
import pytest
from pathlib import Path
from voyager_flyby import stages

def test_stages_dag_flow(tmp_path):
    # Set up a clean database for testing stages
    db_path = tmp_path / "stages_test.sqlite"
    # Create the pipeline_checkpoints table
    conn = sqlite3.connect(db_path)
    conn.execute("""
        CREATE TABLE pipeline_checkpoints (
            stage_name TEXT PRIMARY KEY,
            completed_at TEXT NOT NULL,
            parameters TEXT NOT NULL,
            status TEXT NOT NULL
        )
    """)
    conn.commit()
    conn.close()

    # Enable dependency checks for this test
    stages.BYPASS_DEPENDENCY_VERIFICATION = False

    # Dynamic validation mocking: only stages in this set will be considered valid
    valid_stages = set()
    
    # We use a helper function to avoid late-binding closure issues in lambdas
    def make_validator(stage_name):
        return lambda path: stage_name in valid_stages

    for name, stage in stages.STAGES.items():
        stage.is_valid = make_validator(name)

    # Initially, 'ingest' is not valid, so status is PENDING.
    # But because it has no predecessors, it is runnable.
    status = stages.get_pipeline_status(db_path)
    ingest_status = [s for s in status if s["name"] == "ingest"][0]
    assert ingest_status["status"] == "PENDING"
    assert ingest_status["runnable"] is True

    # 'flag_bad' should NOT be runnable (requires 'ingest')
    flag_bad_status = [s for s in status if s["name"] == "flag_bad"][0]
    assert flag_bad_status["status"] == "PENDING"
    assert flag_bad_status["runnable"] is False

    # Attempting to run flag_bad directly should raise RuntimeError
    with pytest.raises(RuntimeError, match="predecessor stage 'Ingestion' has not completed"):
        stages.verify_stage_dependencies(db_path, "flag_bad")

    # Mark ingest complete and make it valid
    valid_stages.add("ingest")
    stages.mark_stage_complete(db_path, "ingest")
    assert stages.is_stage_complete(db_path, "ingest") is True

    # Now flag_bad should be runnable
    status = stages.get_pipeline_status(db_path)
    flag_bad_status = [s for s in status if s["name"] == "flag_bad"][0]
    assert flag_bad_status["runnable"] is True
