import sqlite3
import pandas as pd
conn = sqlite3.connect("data/voyager_cache.___sqlite")
query = """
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
                a.spring_center_x,
                a.spring_center_y,
                a.cog_x,
                a.cog_y,
                a.synth3d_center_x,
                a.synth3d_center_y,
                a.synth3d_radius,
                a.synth3d_ring_inclination,
                a.synth3d_ring_roll,
                a.synth3d_illum_azimuth,
                a.synth3d_illum_phase,
                a.synth3d_trunc_left,
                a.synth3d_trunc_right,
                a.synth3d_trunc_top,
                a.synth3d_trunc_bottom,
                g.observer_ring_elevation_deg,
                g.phase_angle_deg,
                g.resolution_km_per_px
            FROM image_metadata m
            LEFT JOIN image_analysis a USING (img_member)
            LEFT JOIN images i ON i.file_path = m.img_member
            LEFT JOIN image_geometry g USING (image_id)
            WHERE m.is_target = 1
              AND (
                (m.start_time >= '1980-10-20' AND m.start_time < '1980-12-01' AND m.instrument_name LIKE '%WIDE ANGLE%')
                OR
                ((m.start_time < '1980-10-20' OR m.start_time >= '1980-12-01') AND m.instrument_name NOT LIKE '%WIDE ANGLE%')
              )
"""
df = pd.read_sql_query(query, conn)
print("Rows matched:", len(df))
print("Geometry non-nulls:", df['observer_ring_elevation_deg'].notnull().sum())
conn.close()
