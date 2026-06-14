import sqlite3
import os
from voyager_flyby import filters

def query_db(db_path):
    print(f"\n==================================================")
    print(f"Checking Database: {db_path}")
    print(f"Exists: {os.path.exists(db_path)}")
    if not os.path.exists(db_path):
        return
    print(f"Size: {os.path.getsize(db_path)} bytes")
    
    conn = sqlite3.connect(db_path)
    # Configure rows to be dictionaries
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    
    try:
        # Get count of tables
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables = [row[0] for row in cursor.fetchall()]
        print(f"Tables: {', '.join(tables)}")
        
        if "image_analysis" not in tables:
            print("image_analysis table NOT found!")
            return
            
        cursor.execute("SELECT COUNT(*) FROM image_analysis")
        total_analysis = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM image_analysis WHERE synth_center_x IS NOT NULL")
        completed_any = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM image_analysis WHERE synth_center_x IS NOT NULL AND dirty_synthesis = 0")
        completed_clean = cursor.fetchone()[0]
        
        print(f"Total rows in image_analysis: {total_analysis}")
        print(f"Rows with synth_center_x IS NOT NULL: {completed_any}")
        print(f"Rows with synth_center_x IS NOT NULL and dirty_synthesis = 0: {completed_clean}")
        
        # Query matching filters
        # Join image_metadata (m) and image_analysis (a)
        # Note: filters.VALID_IMAGE_WITH_PICKLE_SQL has references to m and a.
        # Let's execute the full query to simulate pipeline.py
        query = f"""
            SELECT COUNT(*) 
            FROM image_metadata m
            LEFT JOIN image_analysis a ON m.img_member = a.img_member
            WHERE {filters.VALID_IMAGE_WITH_PICKLE_SQL}
        """
        cursor.execute(query)
        total_valid = cursor.fetchone()[0]
        print(f"Total valid target images matching filters: {total_valid}")
        
        # Fetch all valid records sorted by start_time
        query_all = f"""
            SELECT m.img_member, m.pickle_path, a.synth_center_x, a.dirty_synthesis
            FROM image_metadata m
            LEFT JOIN image_analysis a ON m.img_member = a.img_member
            WHERE {filters.VALID_IMAGE_WITH_PICKLE_SQL}
            ORDER BY m.start_time ASC
        """
        cursor.execute(query_all)
        records = [dict(row) for row in cursor.fetchall()]
        
        # 10% run (step=10)
        step = 10
        records_10 = records[::step]
        total_10 = len(records_10)
        
        completed_10 = [r for r in records_10 if r["synth_center_x"] is not None and r.get("dirty_synthesis", 0) == 0]
        
        print(f"10% Run (step=10) statistics:")
        print(f"  Total frames: {total_10}")
        print(f"  Completed:    {len(completed_10)} / {total_10} ({len(completed_10)/total_10*100:.2f}%)")
        
        if len(completed_10) > 0:
            print(f"  First completed frame: {completed_10[0]['img_member']}")
            print(f"  Last completed frame:  {completed_10[-1]['img_member']}")
            
        # Let's print the first 5 completed frames across the whole DB to see if any exist
        cursor.execute("""
            SELECT img_member, synth_center_x, dirty_synthesis 
            FROM image_analysis 
            WHERE synth_center_x IS NOT NULL 
            LIMIT 5
        """)
        any_completed_rows = cursor.fetchall()
        if any_completed_rows:
            print("\nFirst 5 completed frames in image_analysis table:")
            for r in any_completed_rows:
                print(f"  {r[0]}: synth_center_x={r[1]}, dirty_synthesis={r[2]}")
                
    except Exception as e:
        print(f"Error querying database: {e}")
    finally:
        conn.close()

if __name__ == "__main__":
    query_db("data/cache/voyager_cache.sqlite")
    query_db("data/voyager_cache.___sqlite")
