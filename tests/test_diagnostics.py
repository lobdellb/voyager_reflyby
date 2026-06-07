import pytest
import sqlite3
import pandas as pd
from pathlib import Path
import marimo
import src.analysis.diagnostics_dashboard as dd
import src.analysis.temporal_registration_analysis as tra

def test_dashboard_imports_and_app():
    # Verify that the dashboard modules import successfully
    # and have valid marimo App instances.
    assert hasattr(dd, "app")
    assert isinstance(dd.app, marimo.App)
    
    assert hasattr(tra, "app")
    assert isinstance(tra.app, marimo.App)

def test_dashboard_schema_queries(tmp_path):
    # Set up a mock database to test queries
    db_file = tmp_path / "mock_voyager_cache.sqlite"
    conn = sqlite3.connect(str(db_file))
    
    # Create tables with correct schema
    conn.execute("""
        CREATE TABLE image_metadata (
            img_member TEXT UNIQUE,
            start_time TEXT,
            exposure_duration TEXT,
            filter_name TEXT,
            instrument_name TEXT,
            image_lines TEXT,
            image_line_samples TEXT,
            pickle_path TEXT,
            is_target INTEGER
        )
    """)
    conn.execute("""
        CREATE TABLE image_analysis (
            img_member TEXT UNIQUE,
            saturn_center_x REAL,
            saturn_center_y REAL,
            saturn_radius REAL,
            cog_x REAL,
            cog_y REAL,
            cog_std REAL,
            flagged_bad INTEGER DEFAULT 0
        )
    """)
    conn.execute("""
        CREATE TABLE temporal_registration (
            frame_n_id TEXT,
            frame_n_plus_1_id TEXT,
            objective_name TEXT,
            dx INTEGER,
            dy INTEGER,
            score REAL,
            second_best_score REAL,
            score_gap REAL,
            is_best_on_search_boundary INTEGER
        )
    """)
    
    # Insert a dummy record
    conn.execute("""
        INSERT INTO image_metadata (img_member, start_time, instrument_name, is_target)
        VALUES ('img1', '1980-11-12T18:00:00Z', 'WIDE ANGLE', 1)
    """)
    conn.execute("""
        INSERT INTO image_analysis (img_member, saturn_center_x, saturn_center_y, saturn_radius, cog_x, cog_y, cog_std)
        VALUES ('img1', 500.0, 500.0, 100.0, 500.2, 499.8, 10.0)
    """)
    conn.execute("""
        INSERT INTO temporal_registration (frame_n_id, frame_n_plus_1_id, objective_name, dx, dy, score, second_best_score, score_gap, is_best_on_search_boundary)
        VALUES ('img1', 'img2', 'zscore_intensity', 2, -3, 0.95, 0.80, 0.15, 0)
    """)
    conn.commit()
    conn.close()
    
    # Test query logic to ensure no SQLite syntax/schema errors
    conn = sqlite3.connect(str(db_file))
    
    # Check df query
    df_query = """
        SELECT 
            m.img_member,
            m.start_time,
            m.exposure_duration,
            m.filter_name,
            m.instrument_name,
            m.image_lines,
            m.image_line_samples,
            m.pickle_path,
            a.saturn_center_x,
            a.saturn_center_y,
            a.saturn_radius,
            a.cog_x,
            a.cog_y,
            a.cog_std,
            a.flagged_bad
        FROM image_metadata m
        LEFT JOIN image_analysis a USING (img_member)
        WHERE m.is_target = 1
          AND (
            (m.start_time >= '1980-10-20' AND m.start_time < '1980-12-01' AND m.instrument_name LIKE '%WIDE ANGLE%')
            OR
            ((m.start_time < '1980-10-20' OR m.start_time >= '1980-12-01') AND m.instrument_name NOT LIKE '%WIDE ANGLE%')
          )
    """
    df = pd.read_sql_query(df_query, conn)
    assert len(df) == 1
    
    # Check df_reg query
    reg_query = """
        SELECT 
            tr.frame_n_id,
            tr.frame_n_plus_1_id,
            tr.objective_name,
            tr.dx,
            tr.dy,
            tr.score,
            tr.second_best_score,
            tr.score_gap,
            tr.is_best_on_search_boundary,
            m_n.start_time AS start_time_n,
            m_n.pickle_path AS pickle_path_n,
            m_n_plus_1.pickle_path AS pickle_path_n_plus_1
        FROM temporal_registration tr
        LEFT JOIN image_metadata m_n ON tr.frame_n_id = m_n.img_member
        LEFT JOIN image_metadata m_n_plus_1 ON tr.frame_n_plus_1_id = m_n_plus_1.img_member
    """
    df_reg = pd.read_sql_query(reg_query, conn)
    assert len(df_reg) == 1
    conn.close()
