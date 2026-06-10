import pytest
import sqlite3
import numpy as np
import pandas as pd
from unittest.mock import patch

from voyager_flyby import cache
from tools.diagnose_failures import compute_diagnostics

def test_compute_diagnostics_math(tmp_path):
    # Create a temporary mock database
    db_file = tmp_path / "mock_diagnose_failures.sqlite"
    
    # We will patch DB_PATH in cache to point to this temp DB file
    with patch("voyager_flyby.cache.DB_PATH", db_file):
        conn = sqlite3.connect(str(db_file))
        
        # Create necessary tables
        conn.execute("""
            CREATE TABLE image_analysis (
                img_member TEXT UNIQUE,
                cog_x REAL,
                cog_y REAL
            )
        """)
        conn.execute("""
            CREATE TABLE temporal_registration (
                frame_n_id TEXT,
                frame_n_plus_1_id TEXT,
                objective_name TEXT,
                dx INTEGER,
                dy INTEGER
            )
        """)
        conn.execute("""
            CREATE TABLE temporal_registration_2step (
                frame_n_id TEXT,
                frame_n_plus_2_id TEXT,
                objective_name TEXT,
                dx INTEGER,
                dy INTEGER
            )
        """)
        conn.execute("""
            CREATE TABLE temporal_registration_backward (
                frame_n_id TEXT,
                frame_n_plus_1_id TEXT,
                objective_name TEXT,
                dx INTEGER,
                dy INTEGER
            )
        """)
        
        # Insert test data:
        # Frame N=0: img_000, cog=(500.0, 500.0)
        # Frame N=1: img_001, cog=(502.0, 503.0) -> COG shift = (-2.0, -3.0)
        # Frame N=2: img_002, cog=(505.0, 507.0) -> COG shift = (-3.0, -4.0)
        
        conn.execute("INSERT INTO image_analysis (img_member, cog_x, cog_y) VALUES ('img_000', 500.0, 500.0)")
        conn.execute("INSERT INTO image_analysis (img_member, cog_x, cog_y) VALUES ('img_001', 502.0, 503.0)")
        conn.execute("INSERT INTO image_analysis (img_member, cog_x, cog_y) VALUES ('img_002', 505.0, 507.0)")
        
        # Case 1: Perfectly consistent alignment for zscore_intensity
        # Forward: dx_n_to_n1 = -2, dy_n_to_n1 = -3
        # Forward: dx_n1_to_n2 = -3, dy_n1_to_n2 = -4
        # 2-step:  dx_n_to_n2 = -5, dy_n_to_n2 = -7
        # Backward: dx_n1_to_n = 2, dy_n1_to_n = 3
        # Backward: dx_n2_to_n1 = 3, dy_n2_to_n1 = 4
        conn.execute("""
            INSERT INTO temporal_registration (frame_n_id, frame_n_plus_1_id, objective_name, dx, dy)
            VALUES ('img_000', 'img_001', 'zscore_intensity', -2, -3)
        """)
        conn.execute("""
            INSERT INTO temporal_registration (frame_n_id, frame_n_plus_1_id, objective_name, dx, dy)
            VALUES ('img_001', 'img_002', 'zscore_intensity', -3, -4)
        """)
        conn.execute("""
            INSERT INTO temporal_registration_2step (frame_n_id, frame_n_plus_2_id, objective_name, dx, dy)
            VALUES ('img_000', 'img_002', 'zscore_intensity', -5, -7)
        """)
        conn.execute("""
            INSERT INTO temporal_registration_backward (frame_n_id, frame_n_plus_1_id, objective_name, dx, dy)
            VALUES ('img_000', 'img_001', 'zscore_intensity', 2, 3)
        """)
        conn.execute("""
            INSERT INTO temporal_registration_backward (frame_n_id, frame_n_plus_1_id, objective_name, dx, dy)
            VALUES ('img_001', 'img_002', 'zscore_intensity', 3, 4)
        """)
        
        # Case 1b: Perfectly consistent alignment for stacked_fusion
        conn.execute("""
            INSERT INTO temporal_registration (frame_n_id, frame_n_plus_1_id, objective_name, dx, dy)
            VALUES ('img_000', 'img_001', 'stacked_fusion', -2, -3)
        """)
        conn.execute("""
            INSERT INTO temporal_registration (frame_n_id, frame_n_plus_1_id, objective_name, dx, dy)
            VALUES ('img_001', 'img_002', 'stacked_fusion', -3, -4)
        """)
        conn.execute("""
            INSERT INTO temporal_registration_2step (frame_n_id, frame_n_plus_2_id, objective_name, dx, dy)
            VALUES ('img_000', 'img_002', 'stacked_fusion', -5, -7)
        """)
        conn.execute("""
            INSERT INTO temporal_registration_backward (frame_n_id, frame_n_plus_1_id, objective_name, dx, dy)
            VALUES ('img_000', 'img_001', 'stacked_fusion', 2, 3)
        """)
        conn.execute("""
            INSERT INTO temporal_registration_backward (frame_n_id, frame_n_plus_1_id, objective_name, dx, dy)
            VALUES ('img_001', 'img_002', 'stacked_fusion', 3, 4)
        """)
        
        # Case 2: Inconsistent alignment for gradient_magnitude
        # Forward: dx = 20, dy = -3 (cog error = 22 > 10) -> COG Failure!
        # 2-step: dx = 10, dy = 10 (loop error = 18.38 > 1.5) -> Loop Failure!
        # Backward: dx = 5, dy = 5 (fb error = sqrt(25^2 + 2^2) = 25.08 > 1) -> FB Failure!
        conn.execute("""
            INSERT INTO temporal_registration (frame_n_id, frame_n_plus_1_id, objective_name, dx, dy)
            VALUES ('img_000', 'img_001', 'gradient_magnitude', 20, -3)
        """)
        conn.execute("""
            INSERT INTO temporal_registration (frame_n_id, frame_n_plus_1_id, objective_name, dx, dy)
            VALUES ('img_001', 'img_002', 'gradient_magnitude', -3, -4)
        """)
        conn.execute("""
            INSERT INTO temporal_registration_2step (frame_n_id, frame_n_plus_2_id, objective_name, dx, dy)
            VALUES ('img_000', 'img_002', 'gradient_magnitude', 10, 10)
        """)
        conn.execute("""
            INSERT INTO temporal_registration_backward (frame_n_id, frame_n_plus_1_id, objective_name, dx, dy)
            VALUES ('img_000', 'img_001', 'gradient_magnitude', 5, 5)
        """)
        conn.execute("""
            INSERT INTO temporal_registration_backward (frame_n_id, frame_n_plus_1_id, objective_name, dx, dy)
            VALUES ('img_001', 'img_002', 'gradient_magnitude', 3, 4)
        """)
        
        conn.commit()
        conn.close()
        
        # Run diagnostics on the mock DB
        summary = compute_diagnostics()
        
        # Verify Case 1 (zscore_intensity): 0 failures
        assert summary["zscore_intensity"]["cog_failures"] == 0
        assert summary["zscore_intensity"]["loop_failures"] == 0
        assert summary["zscore_intensity"]["fb_failures"] == 0
        assert summary["zscore_intensity"]["unique_failures"] == 0
        
        # Verify Case 1b (stacked_fusion): 0 failures
        assert summary["stacked_fusion"]["cog_failures"] == 0
        assert summary["stacked_fusion"]["loop_failures"] == 0
        assert summary["stacked_fusion"]["fb_failures"] == 0
        assert summary["stacked_fusion"]["unique_failures"] == 0
        
        # Verify Case 2 (gradient_magnitude): failures detected
        assert summary["gradient_magnitude"]["cog_failures"] == 1
        assert summary["gradient_magnitude"]["loop_failures"] == 1
        assert summary["gradient_magnitude"]["fb_failures"] == 1
        assert summary["gradient_magnitude"]["unique_failures"] == 2
        
def test_failure_dashboard_imports_and_app():
    import marimo
    import src.analysis.registration_failure_dashboard as rfd
    assert hasattr(rfd, "app")
    assert isinstance(rfd.app, marimo.App)
