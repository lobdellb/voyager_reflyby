import pytest
import sqlite3
import pickle
import numpy as np
from pathlib import Path
from unittest.mock import patch, MagicMock
from voyager_flyby import pipeline, cache, config

def test_temporal_stabilization_offset_accumulation(tmp_path, monkeypatch):
    # Setup mock file paths and database paths
    monkeypatch.setattr(cache, "DB_PATH", tmp_path / "cache.sqlite")
    cache.init_cache()
    
    # Create test pickle images
    img1_pkl = tmp_path / "img1.pkl"
    img2_pkl = tmp_path / "img2.pkl"
    
    arr1 = np.ones((100, 100)) * 50
    arr2 = np.ones((100, 100)) * 60
    
    with open(img1_pkl, "wb") as f:
        pickle.dump(arr1, f)
    with open(img2_pkl, "wb") as f:
        pickle.dump(arr2, f)
        
    # Populate mock database records
    conn = cache.get_db_connection()
    conn.execute("""
        INSERT INTO image_metadata (img_member, start_time, pickle_path, is_target, instrument_name)
        VALUES ('img1', '1980-11-12T18:00:00Z', ?, 1, 'WIDE ANGLE')
    """, (str(img1_pkl),))
    conn.execute("""
        INSERT INTO image_metadata (img_member, start_time, pickle_path, is_target, instrument_name)
        VALUES ('img2', '1980-11-12T18:10:00Z', ?, 1, 'WIDE ANGLE')
    """, (str(img2_pkl),))
    conn.execute("""
        INSERT INTO image_analysis (img_member, cog_x, cog_y)
        VALUES ('img1', 50.0, 50.0)
    """)
    conn.execute("""
        INSERT INTO image_analysis (img_member, cog_x, cog_y)
        VALUES ('img2', 50.0, 50.0)
    """)
    
    # Store registration offsets (dx=3, dy=-4)
    conn.execute("""
        INSERT INTO temporal_registration (frame_n_id, frame_n_plus_1_id, objective_name, dx, dy, score, score_gap, is_best_on_search_boundary)
        VALUES ('img1', 'img2', 'signed_gradient', 3, -4, 0.95, 0.15, 0)
    """)
    conn.commit()
    conn.close()
    
    # Modify EXPORT_PADDING_PX to fit within test image sizes
    monkeypatch.setattr(config, "EXPORT_PADDING_PX", 50)
    
    # Execute the export function
    pipeline.export_temporal_stabilized_images("signed_gradient")
    
    # Assert exported files were created
    export_dir = tmp_path / "temporal_stabilized_images_signed_gradient"
    assert export_dir.exists()
    assert (export_dir / "frame_00000.jpg").exists()
    assert (export_dir / "frame_00001.jpg").exists()
