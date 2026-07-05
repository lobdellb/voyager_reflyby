import argparse
import sqlite3
import pandas as pd
import requests
import json
import logging
import sys
from pathlib import Path
from typing import Dict, Any

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

def get_db_connection(db_path="data/cache/voyager_cache.sqlite"):
    """Returns a connection to the SQLite database."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn

def safe_midpoint(val1, val2):
    def to_float(v):
        if v is None or v == "" or pd.isna(v):
            return None
        try:
            return float(v)
        except (ValueError, TypeError):
            return None
            
    v1 = to_float(val1)
    v2 = to_float(val2)
    
    if v1 is None and v2 is None:
        return None
    if v1 is None:
        return v2
    if v2 is None:
        return v1
    return (v1 + v2) / 2.0

def fetch_opus_data():
    """Fetches geometry metadata for Voyager ISS Saturn images from OPUS."""
    url = "https://opus.pds-rings.seti.org/opus/api/data.json"
    
    # We want these specific columns from OPUS
    cols = [
        "opusid",
        "instrument",
        "time1",
        "target",
        "SURFACEGEOsaturn_phase1", "SURFACEGEOsaturn_phase2",
        "SURFACEGEOsaturn_incidence1", "SURFACEGEOsaturn_incidence2",
        "SURFACEGEOsaturn_emission1", "SURFACEGEOsaturn_emission2",
        "RINGGEOringcenterphase1", "RINGGEOringcenterphase2",
        "RINGGEOringcenterincidence1", "RINGGEOringcenterincidence2",
        "RINGGEOringcenteremission1", "RINGGEOringcenteremission2",
        "RINGGEOsolarringelevation1", "RINGGEOsolarringelevation2",
        "RINGGEOobserverringelevation1", "RINGGEOobserverringelevation2",
        "RINGGEOsolarringopeningangle1", "RINGGEOsolarringopeningangle2",
        "RINGGEOobserverringopeningangle1", "RINGGEOobserverringopeningangle2",
        "RINGGEOringpolepositionangle",
        "RINGGEOringpoleclockangle",
        "RINGGEOcenterxcoordinate",
        "RINGGEOcenterycoordinate",
        "RINGGEOringcenterdistance1", "RINGGEOringcenterdistance2",
        "RINGGEOresolution1", "RINGGEOresolution2",
        "SURFACEGEOsaturn_centerdistance1", "SURFACEGEOsaturn_centerdistance2",
        "SURFACEGEOsaturn_subobserverplanetographiclatitude1", "SURFACEGEOsaturn_subobserverplanetographiclatitude2",
        "SURFACEGEOsaturn_observerlongitude1", "SURFACEGEOsaturn_observerlongitude2"
    ]
    
    params = {
        "surfacegeometrytargetname": "SATURN",
        "instrumentid": "Voyager ISS",
        "cols": ",".join(cols),
        "limit": 100000,
        "mission": "Voyager"
    }
    
    logging.info("Calling OPUS API...")
    resp = requests.get(url, params=params)
    resp.raise_for_status()
    data = resp.json()
    
    columns = data["columns"]
    rows = data["page"]
    
    df = pd.DataFrame(rows, columns=columns)
    logging.info(f"Fetched {len(df)} records from OPUS")
    return df

def seed_images_table(conn):
    """Reads image_metadata and inserts into images table if not already there."""
    cursor = conn.cursor()
    cursor.execute("SELECT id, img_member, lbl_data FROM image_metadata")
    rows = cursor.fetchall()
    
    # Check what is already in images table
    cursor.execute("SELECT file_path FROM images")
    existing = {r["file_path"] for r in cursor.fetchall()}
    
    to_insert = []
    for r in rows:
        file_path = r["img_member"]
        if file_path in existing:
            continue
            
        lbl = json.loads(r["lbl_data"])
        product_id = lbl.get("PRODUCT_ID")
        obs_time = lbl.get("IMAGE_TIME")
        spacecraft = lbl.get("INSTRUMENT_HOST_NAME")
        instrument = lbl.get("INSTRUMENT_NAME")
        camera = lbl.get("INSTRUMENT_ID")
        filter_name = lbl.get("FILTER_NAME")
        target_name = lbl.get("TARGET_NAME")
        
        to_insert.append((
            file_path, product_id, None, obs_time, spacecraft, instrument, camera, filter_name, target_name, r["lbl_data"]
        ))
        
    if to_insert:
        cursor.executemany("""
            INSERT INTO images (
                file_path, product_id, opus_id, observation_time_utc,
                spacecraft, instrument, camera, filter_name, target_name, raw_image_metadata
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, to_insert)
        conn.commit()
        logging.info(f"Seeded {len(to_insert)} new images into 'images' table.")

def import_opus(args):
    """
    1. Query existing `image_metadata` to get the temporal bounds and product IDs.
    2. Call PDS OPUS API.
    3. Match the fetched OPUS records to local images.
    4. Compute normalized geometry fields.
    5. Insert records into `images` and `image_geometry` tables.
    """
    logging.info("Starting OPUS import...")
    conn = get_db_connection(args.db)
    seed_images_table(conn)
    
    df_opus = fetch_opus_data()
    
    # Get local images
    local_images = pd.read_sql("SELECT image_id, file_path, product_id, observation_time_utc FROM images", conn)
    
    # Match OPUS to local images. We can use product_id match.
    # OPUS ID for Voyager ISS usually embeds the image number, but OPUS API has a 'Product ID' or we can match on observation time
    # Let's see what columns we actually got from OPUS
    logging.info(f"OPUS columns received: {df_opus.columns.tolist()}")
    
    # We will try to map OPUS rows to our local images by extracting product_id from opusid or matching time
    # Example OPUS ID: vg-iss-1-s-c3250013 -> corresponds to image number 32500.13
    # Our Product ID: C3480147_GEOMED.IMG -> base is C3480147
    
    def extract_base_product(opus_id):
        # vg-iss-1-s-c3250013 -> C3250013
        parts = opus_id.split("-")
        return parts[-1].upper() if len(parts) > 0 else opus_id
    
    df_opus["base_product"] = df_opus["OPUS ID"].apply(extract_base_product)
    
    def get_local_base(product_id):
        if not product_id:
            return ""
        # C3480147_GEOMED.IMG -> C3480147
        return product_id.split("_")[0].upper()
        
    local_images["base_product"] = local_images["product_id"].apply(get_local_base)
    
    matched = pd.merge(local_images, df_opus, on="base_product", how="left")
    
    unmatched = matched[matched["OPUS ID"].isna()]
    logging.info(f"Total local images: {len(local_images)}")
    logging.info(f"Matched images: {len(local_images) - len(unmatched)}")
    logging.info(f"Unmatched images: {len(unmatched)}")
    
    # Normalize and insert
    cursor = conn.cursor()
    cursor.execute("DELETE FROM image_geometry") # Clear existing for fresh import
    
    geom_inserts = []
    update_images = []
    
    for _, row in matched.iterrows():
        image_id = row["image_id"]
        if not pd.isna(row["OPUS ID"]):
            update_images.append((row["OPUS ID"], image_id))
        
        def mp(col1, col2):
            if pd.isna(row.get(col1)): return None
            return safe_midpoint(row.get(col1), row.get(col2))
            
        def sf(val):
            if pd.isna(val) or val is None or val == "": return None
            try: return float(val)
            except (ValueError, TypeError): return None
            
        geom = {
            "image_id": image_id,
            "observation_time_utc": row["observation_time_utc"],
            "geometry_source": "OPUS" if not pd.isna(row["OPUS ID"]) else "INTERPOLATED",
            "raw_geometry_metadata": row[df_opus.columns].to_json() if not pd.isna(row["OPUS ID"]) else None,
            
            "phase_angle_deg": mp("Observed Phase Angle (Min) [Saturn] (degrees)", "Observed Phase Angle (Max) [Saturn] (degrees)"),
            "incidence_angle_deg": mp("Observed Incidence Angle (Min) [Saturn] (degrees)", "Observed Incidence Angle (Max) [Saturn] (degrees)"),
            "emission_angle_deg": mp("Observed Emission Angle (Min) [Saturn] (degrees)", "Observed Emission Angle (Max) [Saturn] (degrees)"),
            
            "ring_center_phase_angle_deg": mp("Ring Center Phase (Min) [Ring] (degrees)", "Ring Center Phase (Max) [Ring] (degrees)"),
            "ring_center_incidence_angle_deg": mp("Ring Center Incidence (Min) [Ring] (degrees)", "Ring Center Incidence (Max) [Ring] (degrees)"),
            "ring_center_emission_angle_deg": mp("Ring Center Emission (Min) [Ring] (degrees)", "Ring Center Emission (Max) [Ring] (degrees)"),
            
            "solar_ring_elevation_deg": mp("Solar Ring Elevation (Min) [Ring] (degrees)", "Solar Ring Elevation (Max) [Ring] (degrees)"),
            "observer_ring_elevation_deg": mp("Observer Ring Elevation (Min) [Ring] (degrees)", "Observer Ring Elevation (Max) [Ring] (degrees)"),
            
            "solar_ring_opening_angle_deg": mp("Ring Center Opening Angle to Sun (Min) [Ring] (degrees)", "Ring Center Opening Angle to Sun (Max) [Ring] (degrees)"),
            "observer_ring_opening_angle_deg": mp("Ring Center Opening Angle to Observer (Min) [Ring] (degrees)", "Ring Center Opening Angle to Observer (Max) [Ring] (degrees)"),
            
            "ring_pole_position_angle_deg": sf(row.get("Ring Pole Position Angle [Ring] (degrees)")),
            "ring_pole_clock_angle_deg": sf(row.get("Ring Pole Clock Angle [Ring] (degrees)")),
            
            "ring_center_x_px": sf(row.get("Center X Coordinate [Ring]")),
            "ring_center_y_px": sf(row.get("Center Y Coordinate [Ring]")),
            "ring_diameter_px": None, # Not directly in OPUS, may need to be derived
            
            "spacecraft_distance_km": mp("Body Center Distance (Min) [Saturn] (km)", "Body Center Distance (Max) [Saturn] (km)"),
            "ring_center_distance_km": mp("Ring Center Distance (Min) [Ring] (km)", "Ring Center Distance (Max) [Ring] (km)"),
            "resolution_km_per_px": mp("Observed Resolution (Min) [Ring] (km/pixel)", "Observed Resolution (Max) [Ring] (km/pixel)"),
            
            "spacecraft_saturn_radius_rs": None, # Derived later or from trajectory
            "spacecraft_saturn_longitude_deg": mp("West Longitude WRT Observer (Min) [Saturn] (degrees)", "West Longitude WRT Observer (Max) [Saturn] (degrees)"),
            "spacecraft_saturn_latitude_deg": mp("Sub-Observer Planetographic Latitude (Min) [Saturn] (degrees)", "Sub-Observer Planetographic Latitude (Max) [Saturn] (degrees)"),
        }
        
        # For columns that might not have exact names in OPUS response, we handle gracefully using get() which returns None
        # Let's map dynamically based on actual response keys if needed
        # We will iterate and build the insert tuple
        keys = ["image_id", "observation_time_utc", "geometry_source", "raw_geometry_metadata",
                "phase_angle_deg", "incidence_angle_deg", "emission_angle_deg",
                "ring_center_phase_angle_deg", "ring_center_incidence_angle_deg", "ring_center_emission_angle_deg",
                "solar_ring_elevation_deg", "observer_ring_elevation_deg",
                "solar_ring_opening_angle_deg", "observer_ring_opening_angle_deg",
                "ring_pole_position_angle_deg", "ring_pole_clock_angle_deg",
                "ring_center_x_px", "ring_center_y_px", "ring_diameter_px",
                "spacecraft_distance_km", "ring_center_distance_km", "resolution_km_per_px",
                "spacecraft_saturn_radius_rs", "spacecraft_saturn_longitude_deg", "spacecraft_saturn_latitude_deg"]
                
        geom_inserts.append(tuple(geom.get(k) for k in keys))
        
    if update_images:
        cursor.executemany("UPDATE images SET opus_id = ? WHERE image_id = ?", update_images)
        
    if geom_inserts:
        qmarks = ",".join(["?"] * len(keys))
        cursor.executemany(f"INSERT INTO image_geometry ({','.join(keys)}) VALUES ({qmarks})", geom_inserts)
        
    conn.commit()
    logging.info("Completed OPUS import.")

def import_spacecraft_trajectory(args):
    """
    1. Call JPL Horizons API for Voyager 1.
    2. Cache or save trajectory locally/DB.
    """
    logging.info("Starting spacecraft trajectory import...")
    conn = get_db_connection(args.db)
    
    # Get the time span of our images
    cursor = conn.cursor()
    cursor.execute("SELECT MIN(observation_time_utc), MAX(observation_time_utc) FROM images")
    t_min, t_max = cursor.fetchone()
    
    if not t_min or not t_max:
        logging.error("No images found in database. Please run import-opus first.")
        return
        
    start_date = pd.to_datetime(t_min).strftime("%Y-%m-%d")
    end_date = (pd.to_datetime(t_max) + pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    
    url = "https://ssd.jpl.nasa.gov/api/horizons.api"
    # Target: Voyager 1 (-31), Center: Saturn (500@699) -> wait, target=Voyager, center=Saturn is fine
    # Actually Target: 699 (Saturn), Center: @-31 (Voyager 1) for observer quantities
    # Let's request VECTOR from Saturn to Voyager 1.
    # Target = -31, Center = @699
    
    params = {
        "format": "text",
        "COMMAND": "'-31'",
        "CENTER": "'@699'",
        "MAKE_EPHEM": "'YES'",
        "EPHEM_TYPE": "'VECTOR'",
        "START_TIME": f"'{start_date}'",
        "STOP_TIME": f"'{end_date}'",
        "STEP_SIZE": "'1 h'",
        "CSV_FORMAT": "'YES'"
    }
    
    logging.info(f"Fetching trajectory from Horizons: {start_date} to {end_date}...")
    resp = requests.get(url, params=params)
    resp.raise_for_status()
    text = resp.text
    
    # Parse the CSV section between $$SOE and $$EOE
    import re
    match = re.search(r"\$\$SOE(.*?)\$\$EOE", text, re.DOTALL)
    if not match:
        logging.error("Could not find ephemeris data in Horizons response")
        return
        
    csv_data = match.group(1).strip()
    
    # Headers typically: JDTDB, Calendar Date (TDB), X, Y, Z, VX, VY, VZ, LT, RG, RR
    lines = csv_data.split('\n')
    parsed = []
    for line in lines:
        parts = [p.strip() for p in line.split(',')]
        if len(parts) >= 8:
            parsed.append({
                "JDTDB": float(parts[0]),
                "datetime": parts[1].replace("A.D. ", ""),
                "X": float(parts[2]),
                "Y": float(parts[3]),
                "Z": float(parts[4])
            })
            
    df_traj = pd.DataFrame(parsed)
    out_path = Path("data/voyager_1_trajectory.csv")
    df_traj.to_csv(out_path, index=False)
    logging.info(f"Saved {len(df_traj)} trajectory points to {out_path}")

def interpolate_spacecraft_trajectory(args):
    """
    1. Use scipy.interpolate to estimate position at image timestamps.
    2. Update `image_geometry` table.
    """
    from scipy.interpolate import interp1d
    import numpy as np
    
    logging.info("Starting trajectory interpolation...")
    traj_path = Path("data/voyager_1_trajectory.csv")
    if not traj_path.exists():
        logging.error("Trajectory file not found. Run import-spacecraft-trajectory first.")
        return
        
    df_traj = pd.read_csv(traj_path)
    # Convert Horizons datetime to proper datetime. Format is like '1980-Aug-22 00:00:00.0000'
    df_traj['time_utc'] = pd.to_datetime(df_traj['datetime'], format="%Y-%b-%d %H:%M:%S.%f")
    # Convert to unix timestamp for interpolation
    df_traj['ts'] = df_traj['time_utc'].astype('int64') / 1e9
    
    interp_x = interp1d(df_traj['ts'], df_traj['X'], kind='cubic', fill_value='extrapolate')
    interp_y = interp1d(df_traj['ts'], df_traj['Y'], kind='cubic', fill_value='extrapolate')
    interp_z = interp1d(df_traj['ts'], df_traj['Z'], kind='cubic', fill_value='extrapolate')
    
    conn = get_db_connection(args.db)
    df_geom = pd.read_sql("SELECT image_id, observation_time_utc FROM image_geometry", conn)
    if len(df_geom) == 0:
        logging.warning("No geometry records found. Run import-opus first.")
        return
        
    df_geom['time_utc'] = pd.to_datetime(df_geom['observation_time_utc'])
    df_geom['ts'] = df_geom['time_utc'].astype('int64') / 1e9
    
    x_int = interp_x(df_geom['ts'])
    y_int = interp_y(df_geom['ts'])
    z_int = interp_z(df_geom['ts'])
    
    # Calculate radius and lat/lon
    # Vector is from Saturn to Voyager
    r_km = np.sqrt(x_int**2 + y_int**2 + z_int**2)
    # Saturn equatorial radius ~ 60268 km
    r_rs = r_km / 60268.0
    
    lat = np.degrees(np.arcsin(z_int / r_km))
    lon = np.degrees(np.arctan2(y_int, x_int))
    
    cursor = conn.cursor()
    updates = []
    for i, row in df_geom.iterrows():
        updates.append((
            float(r_rs[i]), float(lon[i]), float(lat[i]),
            row['image_id']
        ))
        
    cursor.executemany("""
        UPDATE image_geometry
        SET spacecraft_saturn_radius_rs = ?,
            spacecraft_saturn_longitude_deg = ?,
            spacecraft_saturn_latitude_deg = ?
        WHERE image_id = ?
    """, updates)
    conn.commit()
    logging.info(f"Interpolated trajectory for {len(updates)} images.")

def interpolate_geometry_data(args):
    """
    Interpolates missing geometry fields across time for images that did not match OPUS.
    """
    logging.info("Starting geometry interpolation...")
    conn = get_db_connection(args.db)
    
    df = pd.read_sql("SELECT * FROM image_geometry ORDER BY observation_time_utc ASC", conn)
    if len(df) == 0:
        logging.error("No geometry data available to interpolate.")
        return
        
    df['time_utc'] = pd.to_datetime(df['observation_time_utc'])
    df = df.set_index('time_utc')
    
    # Columns to interpolate
    cols_to_interp = [
        "phase_angle_deg", "incidence_angle_deg", "emission_angle_deg",
        "ring_center_phase_angle_deg", "ring_center_incidence_angle_deg", "ring_center_emission_angle_deg",
        "solar_ring_elevation_deg", "observer_ring_elevation_deg",
        "solar_ring_opening_angle_deg", "observer_ring_opening_angle_deg",
        "ring_pole_position_angle_deg", "ring_pole_clock_angle_deg",
        "ring_center_x_px", "ring_center_y_px", "ring_diameter_px",
        "spacecraft_distance_km", "ring_center_distance_km", "resolution_km_per_px"
    ]
    
    # Interpolate linearly over time
    df[cols_to_interp] = df[cols_to_interp].astype(float)
    df[cols_to_interp] = df[cols_to_interp].interpolate(method='time', limit_direction='both')
    
    # Write back to database
    updates = []
    for _, row in df.iterrows():
        vals = [row[c] for c in cols_to_interp]
        vals.append(row["image_id"])
        updates.append(tuple(vals))
        
    set_clause = ", ".join([f"{c} = ?" for c in cols_to_interp])
    
    cursor = conn.cursor()
    cursor.executemany(f"""
        UPDATE image_geometry
        SET {set_clause}
        WHERE image_id = ?
    """, updates)
    
    conn.commit()
    logging.info(f"Interpolated missing OPUS geometry for {len(updates)} images.")

def summarize(args):
    """
    1. Query database for totals, missingness, parameter ranges.
    2. Output summary.
    """
    logging.info("Generating summary...")
    conn = get_db_connection(args.db)
    
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM images")
    total_images = cursor.fetchone()[0]
    
    cursor.execute("SELECT COUNT(*) FROM image_geometry")
    total_geom = cursor.fetchone()[0]
    
    cursor.execute("SELECT COUNT(*) FROM images WHERE opus_id IS NULL")
    unmatched = cursor.fetchone()[0]
    
    print(f"Number of images: {total_images}")
    print(f"Number of images with geometry: {total_geom}")
    print(f"Number of unmatched images: {unmatched}")
    
    df = pd.read_sql("SELECT * FROM image_geometry", conn)
    
    if len(df) == 0:
        print("No geometry data available.")
        return
        
    print(f"\nTime range: {df['observation_time_utc'].min()} to {df['observation_time_utc'].max()}")
    
    print("\nMissingness by geometry field:")
    missing = df.isna().sum()
    for col, count in missing.items():
        if col not in ["id", "image_id", "observation_time_utc", "geometry_source", "raw_geometry_metadata"]:
            print(f"  {col}: {count} missing")
            
    print("\nKey parameter ranges (Min / Median / Max):")
    key_fields = [
        "phase_angle_deg",
        "observer_ring_opening_angle_deg",
        "solar_ring_opening_angle_deg",
        "observer_ring_elevation_deg",
        "solar_ring_elevation_deg",
        "ring_pole_position_angle_deg",
        "ring_pole_clock_angle_deg",
        "ring_diameter_px",
        "spacecraft_distance_km",
        "spacecraft_saturn_radius_rs",
        "spacecraft_saturn_longitude_deg",
        "spacecraft_saturn_latitude_deg"
    ]
    
    for f in key_fields:
        if f in df.columns and not df[f].isna().all():
            vmin = df[f].min()
            vmed = df[f].median()
            vmax = df[f].max()
            print(f"  {f}: {vmin:.2f} / {vmed:.2f} / {vmax:.2f}")
        else:
            print(f"  {f}: No data")

def main():
    parser = argparse.ArgumentParser(description="Voyager 1 Saturn Geometry Data Collector")
    parser.add_argument("--db", default="data/cache/voyager_cache.sqlite", help="Path to sqlite database")
    subparsers = parser.add_subparsers(dest="command", required=True)

    parser_opus = subparsers.add_parser("import-opus", help="Fetch OPUS metadata and match to images")
    parser_interp_geom = subparsers.add_parser("interpolate-geometry", help="Interpolate missing geometry data")
    parser_trajectory = subparsers.add_parser("import-spacecraft-trajectory", help="Fetch JPL Horizons trajectory")
    parser_interpolate = subparsers.add_parser("interpolate-spacecraft-trajectory", help="Interpolate trajectory onto image timestamps")
    parser_summarize = subparsers.add_parser("summarize", help="Summarize the collected geometry data")

    args = parser.parse_args()

    if args.command == "import-opus":
        import_opus(args)
    elif args.command == "interpolate-geometry":
        interpolate_geometry_data(args)
    elif args.command == "import-spacecraft-trajectory":
        import_spacecraft_trajectory(args)
    elif args.command == "interpolate-spacecraft-trajectory":
        interpolate_spacecraft_trajectory(args)
        try:
            from voyager_flyby import stages
            stages.mark_stage_complete(args.db, "fetch_geometry")
            logging.info("Marked stage 'fetch_geometry' as complete.")
        except Exception as e:
            logging.warning(f"Could not mark stage 'fetch_geometry' complete: {e}")
    elif args.command == "summarize":
        summarize(args)

if __name__ == "__main__":
    main()
