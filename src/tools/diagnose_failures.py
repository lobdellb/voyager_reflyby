#!/usr/bin/env python3
import os
import argparse
import pickle
import sqlite3
import numpy as np
import pandas as pd
from tqdm import tqdm

from voyager_flyby import cache, filters, config
from voyager_flyby.temporal_registration import estimate_all_offsets_for_pair

def estimate_temporal_registration_2step(recompute=False):
    """Run 2-step temporal registration over N -> N+2 frame pairs."""
    cache.init_cache()
    
    if recompute:
        print("Recomputing 2-step temporal registration. Clearing existing cache...")
        cache.clear_temporal_registration_2step()
    
    # Get ordered target images that have pickle paths
    where_clause = f"{filters.VALID_IMAGE_WITH_PICKLE_SQL}"
    records = cache.get_images(where_clause, order_by="ORDER BY m.start_time ASC")
    
    if len(records) < 3:
        print("Not enough images to perform 2-step temporal registration.")
        return
        
    print(f"\n[2-Step Temporal Registration] Processing {len(records) - 2} image pairs (N -> N+2)...")
    
    objectives = [
        "zscore_intensity",
        "gradient_magnitude",
        "signed_gradient",
        "soft_threshold_mask",
        "softmax_objectness",
        "stacked_fusion",
        "stacked_fusion_v2"
    ]
    
    # Fetch all existing entries in memory to avoid query overhead
    conn = cache.get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT frame_n_id, frame_n_plus_2_id, objective_name FROM temporal_registration_2step")
        rows = cursor.fetchall()
        completed = {(r[0], r[1], r[2]) for r in rows}
    except Exception as e:
        print(f"Warning: Could not fetch existing 2-step registrations: {e}")
        completed = set()
    finally:
        conn.close()
        
    batch_results = []
    
    # Simple sliding cache to avoid reloading image pickle files multiple times
    image_cache = {}
    def get_image(pkl_path):
        if pkl_path not in image_cache:
            if len(image_cache) > 10:
                image_cache.pop(next(iter(image_cache)))
            with open(pkl_path, "rb") as f:
                image_cache[pkl_path] = pickle.load(f)
        return image_cache[pkl_path]

    for i in tqdm(range(len(records) - 2), desc="Registering 2-step pairs"):
        ref_row = records[i]
        mov_row = records[i + 2]
        
        ref_id = ref_row["img_member"]
        mov_id = mov_row["img_member"]
        
        ref_pkl = ref_row["pickle_path"]
        mov_pkl = mov_row["pickle_path"]
        
        if not ref_pkl or not os.path.exists(ref_pkl) or not mov_pkl or not os.path.exists(mov_pkl):
            continue
            
        all_completed = all((ref_id, mov_id, obj) in completed for obj in objectives)
        if all_completed:
            continue
            
        try:
            ref_img = get_image(ref_pkl)
            mov_img = get_image(mov_pkl)
        except Exception as e:
            print(f"Error loading image data for 2-step pair {ref_id} -> {mov_id}: {e}")
            continue
            
        cx_ref, cy_ref = ref_row["cog_x"], ref_row["cog_y"]
        cx_mov, cy_mov = mov_row["cog_x"], mov_row["cog_y"]
        
        objectives_to_run = [obj for obj in objectives if (ref_id, mov_id, obj) not in completed]
        if objectives_to_run:
            try:
                offsets = estimate_all_offsets_for_pair(
                    ref_img, mov_img,
                    cx_ref, cy_ref,
                    cx_mov, cy_mov,
                    objectives_to_run,
                    config
                )
                for obj, res in offsets.items():
                    res.update({
                        "frame_n_id": ref_id,
                        "frame_n_plus_2_id": mov_id,
                        "objective_name": obj,
                        "search_radius_x": getattr(config, "TEMPORAL_MATCH_SEARCH_RADIUS_X", 200),
                        "search_radius_y": getattr(config, "TEMPORAL_MATCH_SEARCH_RADIUS_Y", 200),
                        "use_center_of_gravity_prior": int(getattr(config, "USE_CENTER_OF_GRAVITY_PRIOR", True))
                    })
                    batch_results.append(res)
            except Exception as e:
                print(f"Failed to match {ref_id} -> {mov_id} for objectives {objectives_to_run}: {e}")
                
        if len(batch_results) >= 50:
            cache.store_temporal_registration_2step_results(batch_results)
            batch_results.clear()
            
    if batch_results:
        cache.store_temporal_registration_2step_results(batch_results)
        batch_results.clear()
        
    print("[2-Step Temporal Registration] Complete.")


def estimate_temporal_registration_backward(recompute=False):
    """Run backward temporal registration over consecutive frame pairs (aligning N+1 -> N)."""
    cache.init_cache()
    
    if recompute:
        print("Recomputing backward temporal registration. Clearing existing cache...")
        cache.clear_temporal_registration_backward()
        
    # Get ordered target images that have pickle paths
    where_clause = f"{filters.VALID_IMAGE_WITH_PICKLE_SQL}"
    records = cache.get_images(where_clause, order_by="ORDER BY m.start_time ASC")
    
    if len(records) < 2:
        print("Not enough images to perform backward temporal registration.")
        return
        
    print(f"\n[Backward Temporal Registration] Processing {len(records) - 1} consecutive image pairs (N+1 -> N)...")
    
    objectives = [
        "zscore_intensity",
        "gradient_magnitude",
        "signed_gradient",
        "soft_threshold_mask",
        "softmax_objectness",
        "stacked_fusion",
        "stacked_fusion_v2"
    ]
    
    # Fetch all existing entries in memory
    conn = cache.get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT frame_n_id, frame_n_plus_1_id, objective_name FROM temporal_registration_backward")
        rows = cursor.fetchall()
        completed = {(r[0], r[1], r[2]) for r in rows}
    except Exception as e:
        print(f"Warning: Could not fetch existing backward registrations: {e}")
        completed = set()
    finally:
        conn.close()
        
    batch_results = []
    image_cache = {}
    def get_image(pkl_path):
        if pkl_path not in image_cache:
            if len(image_cache) > 10:
                image_cache.pop(next(iter(image_cache)))
            with open(pkl_path, "rb") as f:
                image_cache[pkl_path] = pickle.load(f)
        return image_cache[pkl_path]

    for i in tqdm(range(len(records) - 1), desc="Registering backward pairs"):
        ref_row = records[i]      # Frame N
        mov_row = records[i + 1]  # Frame N+1
        
        ref_id = ref_row["img_member"]
        mov_id = mov_row["img_member"]
        
        ref_pkl = ref_row["pickle_path"]
        mov_pkl = mov_row["pickle_path"]
        
        if not ref_pkl or not os.path.exists(ref_pkl) or not mov_pkl or not os.path.exists(mov_pkl):
            continue
            
        all_completed = all((ref_id, mov_id, obj) in completed for obj in objectives)
        if all_completed:
            continue
            
        try:
            # Swapped roles for backward: Reference template is Frame N+1, Moving target is Frame N
            ref_img = get_image(mov_pkl)
            mov_img = get_image(ref_pkl)
        except Exception as e:
            print(f"Error loading image data for backward pair {ref_id} -> {mov_id}: {e}")
            continue
            
        cx_ref, cy_ref = mov_row["cog_x"], mov_row["cog_y"]  # Frame N+1 center
        cx_mov, cy_mov = ref_row["cog_x"], ref_row["cog_y"]  # Frame N center
        
        objectives_to_run = [obj for obj in objectives if (ref_id, mov_id, obj) not in completed]
        if objectives_to_run:
            try:
                offsets = estimate_all_offsets_for_pair(
                    ref_img, mov_img,
                    cx_ref, cy_ref,
                    cx_mov, cy_mov,
                    objectives_to_run,
                    config
                )
                for obj, res in offsets.items():
                    res.update({
                        "frame_n_id": ref_id,
                        "frame_n_plus_1_id": mov_id,
                        "objective_name": obj,
                        "search_radius_x": getattr(config, "TEMPORAL_MATCH_SEARCH_RADIUS_X", 200),
                        "search_radius_y": getattr(config, "TEMPORAL_MATCH_SEARCH_RADIUS_Y", 200),
                        "use_center_of_gravity_prior": int(getattr(config, "USE_CENTER_OF_GRAVITY_PRIOR", True))
                    })
                    batch_results.append(res)
            except Exception as e:
                print(f"Failed to backward match {ref_id} -> {mov_id} for objectives {objectives_to_run}: {e}")
                
        if len(batch_results) >= 50:
            cache.store_temporal_registration_backward_results(batch_results)
            batch_results.clear()
            
    if batch_results:
        cache.store_temporal_registration_backward_results(batch_results)
        batch_results.clear()
        
    print("[Backward Temporal Registration] Complete.")


def compute_diagnostics():
    """Computes COG Delta, Loop Closure, and Forward-Backward metrics and prints a summary report."""
    conn = cache.get_db_connection()
    try:
        reg1_df = pd.read_sql_query(
            "SELECT frame_n_id, frame_n_plus_1_id, objective_name, dx, dy FROM temporal_registration",
            conn
        )
        reg2_df = pd.read_sql_query(
            "SELECT frame_n_id, frame_n_plus_2_id, objective_name, dx, dy FROM temporal_registration_2step",
            conn
        )
        reg_bw_df = pd.read_sql_query(
            "SELECT frame_n_id, frame_n_plus_1_id, objective_name, dx, dy FROM temporal_registration_backward",
            conn
        )
        cog_df = pd.read_sql_query(
            "SELECT img_member, cog_x, cog_y FROM image_analysis",
            conn
        )
    finally:
        conn.close()

    if reg1_df.empty:
        print("No 1-step registration records found. Cannot run diagnostics.")
        return None

    # Keep COG calculations intact as requested
    cog_x_map = cog_df.set_index("img_member")["cog_x"].to_dict()
    cog_y_map = cog_df.set_index("img_member")["cog_y"].to_dict()
    
    reg1_df["cog_x_n"] = reg1_df["frame_n_id"].map(cog_x_map)
    reg1_df["cog_y_n"] = reg1_df["frame_n_id"].map(cog_y_map)
    reg1_df["cog_x_n1"] = reg1_df["frame_n_plus_1_id"].map(cog_x_map)
    reg1_df["cog_y_n1"] = reg1_df["frame_n_plus_1_id"].map(cog_y_map)
    
    valid_cog = (
        reg1_df["cog_x_n"].notna() & (reg1_df["cog_x_n"] >= 0) &
        reg1_df["cog_y_n"].notna() & (reg1_df["cog_y_n"] >= 0) &
        reg1_df["cog_x_n1"].notna() & (reg1_df["cog_x_n1"] >= 0) &
        reg1_df["cog_y_n1"].notna() & (reg1_df["cog_y_n1"] >= 0)
    )
    
    reg1_df["cog_error"] = np.nan
    
    dx_cog = reg1_df.loc[valid_cog, "cog_x_n"] - reg1_df.loc[valid_cog, "cog_x_n1"]
    dy_cog = reg1_df.loc[valid_cog, "cog_y_n"] - reg1_df.loc[valid_cog, "cog_y_n1"]
    reg1_df.loc[valid_cog, "cog_error"] = np.sqrt(
        (reg1_df.loc[valid_cog, "dx"] - dx_cog) ** 2 +
        (reg1_df.loc[valid_cog, "dy"] - dy_cog) ** 2
    )

    # Loop closure calculation
    df_n_to_n1 = reg1_df[["frame_n_id", "frame_n_plus_1_id", "objective_name", "dx", "dy"]].rename(
        columns={"dx": "dx_n1", "dy": "dy_n1"}
    )
    
    df_n1_to_n2 = reg1_df[["frame_n_id", "frame_n_plus_1_id", "objective_name", "dx", "dy"]].rename(
        columns={
            "frame_n_id": "frame_n_plus_1_id",
            "frame_n_plus_1_id": "frame_n_plus_2_id",
            "dx": "dx_n2",
            "dy": "dy_n2"
        }
    )
    
    df_n_to_n2 = reg2_df[["frame_n_id", "frame_n_plus_2_id", "objective_name", "dx", "dy"]].rename(
        columns={"dx": "dx_n2step", "dy": "dy_n2step"}
    )
    
    merged = pd.merge(df_n_to_n1, df_n1_to_n2, on=["frame_n_plus_1_id", "objective_name"])
    merged = pd.merge(merged, df_n_to_n2, on=["frame_n_id", "frame_n_plus_2_id", "objective_name"])
    
    merged["loop_error"] = np.sqrt(
        (merged["dx_n2step"] - (merged["dx_n1"] + merged["dx_n2"])) ** 2 +
        (merged["dy_n2step"] - (merged["dy_n1"] + merged["dy_n2"])) ** 2
    )

    # Forward-Backward calculation
    df_fb = pd.merge(
        reg1_df[["frame_n_id", "frame_n_plus_1_id", "objective_name", "dx", "dy"]].rename(columns={"dx": "dx_fw", "dy": "dy_fw"}),
        reg_bw_df[["frame_n_id", "frame_n_plus_1_id", "objective_name", "dx", "dy"]].rename(columns={"dx": "dx_bw", "dy": "dy_bw"}),
        on=["frame_n_id", "frame_n_plus_1_id", "objective_name"]
    )
    df_fb["fb_error"] = np.sqrt(
        (df_fb["dx_fw"] + df_fb["dx_bw"]) ** 2 +
        (df_fb["dy_fw"] + df_fb["dy_bw"]) ** 2
    )

    # Master merged dataframe aligned by consecutive pairs (N -> N+1)
    df_all = pd.merge(df_fb, merged[["frame_n_id", "frame_n_plus_1_id", "objective_name", "loop_error"]], on=["frame_n_id", "frame_n_plus_1_id", "objective_name"], how="left")
    
    df_all["cog_x_n"] = df_all["frame_n_id"].map(cog_x_map)
    df_all["cog_y_n"] = df_all["frame_n_id"].map(cog_y_map)
    df_all["cog_x_n1"] = df_all["frame_n_plus_1_id"].map(cog_x_map)
    df_all["cog_y_n1"] = df_all["frame_n_plus_1_id"].map(cog_y_map)
    
    valid_cogs = (
        df_all["cog_x_n"].notna() & (df_all["cog_x_n"] >= 0) &
        df_all["cog_y_n"].notna() & (df_all["cog_y_n"] >= 0) &
        df_all["cog_x_n1"].notna() & (df_all["cog_x_n1"] >= 0) &
        df_all["cog_y_n1"].notna() & (df_all["cog_y_n1"] >= 0)
    )
    
    df_all["cog_error_fw"] = np.nan
    df_all["cog_error_bw"] = np.nan
    
    dx_cog_fw = df_all.loc[valid_cogs, "cog_x_n"] - df_all.loc[valid_cogs, "cog_x_n1"]
    dy_cog_fw = df_all.loc[valid_cogs, "cog_y_n"] - df_all.loc[valid_cogs, "cog_y_n1"]
    
    df_all.loc[valid_cogs, "cog_error_fw"] = np.sqrt(
        (df_all.loc[valid_cogs, "dx_fw"] - dx_cog_fw) ** 2 +
        (df_all.loc[valid_cogs, "dy_fw"] - dy_cog_fw) ** 2
    )
    
    dx_cog_bw = df_all.loc[valid_cogs, "cog_x_n1"] - df_all.loc[valid_cogs, "cog_x_n"]
    dy_cog_bw = df_all.loc[valid_cogs, "cog_y_n1"] - df_all.loc[valid_cogs, "cog_y_n"]
    
    df_all.loc[valid_cogs, "cog_error_bw"] = np.sqrt(
        (df_all.loc[valid_cogs, "dx_bw"] - dx_cog_bw) ** 2 +
        (df_all.loc[valid_cogs, "dy_bw"] - dy_cog_bw) ** 2
    )

    # Summarize results
    objectives = [
        "zscore_intensity",
        "gradient_magnitude",
        "signed_gradient",
        "soft_threshold_mask",
        "softmax_objectness",
        "stacked_fusion",
        "stacked_fusion_v2"
    ]
    
    print("\n" + "=" * 125)
    print("                                   REGISTRATION FAILURE DIAGNOSIS SUMMARY")
    print("=" * 125)
    # Original COG Failures column is commented out but kept intact in calculation code above
    # print(f"{'Objective Function':<25} {'COG Failures (>10px)':<23} {'Loop Failures (>1.5px)':<25} {'FB Failures (>1px)':<20} {'Total Unique Flagged'}")
    print(f"{'Objective Function':<25} {'Loop Failures (>1.5px)':<23} {'FB Failures (>1px)':<20} {'Both Loop & FB (mcount)':<25} {'One Dir Ok':<18} {'Total Unique Flagged'}")
    print("-" * 125)
    
    summary_data = {}
    for obj in objectives:
        # Original COG fails logic preserved but not printed
        cog_fails = reg1_df[(reg1_df["objective_name"] == obj) & (reg1_df["cog_error"] > 10.0)]
        
        loop_fails = merged[(merged["objective_name"] == obj) & (merged["loop_error"] > 1.5)]
        fb_fails = df_fb[(df_fb["objective_name"] == obj) & (df_fb["fb_error"] > 1.0)]
        
        # Calculate new metrics on df_all (aligned per pair)
        df_obj = df_all[df_all["objective_name"] == obj]
        
        # Both loop and FB failed
        both_failed = df_obj[(df_obj["loop_error"] > 1.5) & (df_obj["fb_error"] > 1.0)]
        mcount = len(both_failed)
        
        # One direction or the other was a non-failure (exactly one direction succeeded)
        # Using the COG discrepancy proxy: one direction was close to COG (<=10px) while the other failed (>10px)
        one_dir_ok_mask = (
            ((df_obj["cog_error_fw"] > 10.0) & (df_obj["cog_error_bw"] <= 10.0)) |
            ((df_obj["cog_error_bw"] > 10.0) & (df_obj["cog_error_fw"] <= 10.0))
        )
        one_dir_ok = len(df_obj[one_dir_ok_mask])
        
        failed_pairs = set()
        for _, row in fb_fails.iterrows():
            failed_pairs.add((row["frame_n_id"], row["frame_n_plus_1_id"]))
            
        for _, row in loop_fails.iterrows():
            failed_pairs.add((row["frame_n_id"], row["frame_n_plus_1_id"]))
            failed_pairs.add((row["frame_n_plus_1_id"], row["frame_n_plus_2_id"]))
            
        # Printed output has COG columns commented out and replaces them with Both and One Dir Ok
        print(f"{obj:<25} {len(loop_fails):<23} {len(fb_fails):<20} {mcount:<25} {one_dir_ok:<18} {len(failed_pairs)}")
        
        summary_data[obj] = {
            "cog_failures": len(cog_fails),
            "loop_failures": len(loop_fails),
            "fb_failures": len(fb_fails),
            "mcount": mcount,
            "one_dir_ok": one_dir_ok,
            "unique_failures": len(failed_pairs)
        }
        
    print("=" * 125 + "\n")
    return summary_data

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Diagnose temporal registration failures.")
    parser.add_argument("--recompute", action="store_true", help="Recompute all 2-step/backward registration offsets.")
    args = parser.parse_args()
    
    estimate_temporal_registration_2step(recompute=args.recompute)
    estimate_temporal_registration_backward(recompute=args.recompute)
    compute_diagnostics()
