import os
import tarfile
import pvl
import io
import pickle
import numpy as np
from pathlib import Path
from tqdm import tqdm
from vicar import VicarImage
from voyager_flyby import cache

def find_archives(source_dir: str):
    """Finds all .tar.gz files in the given directory."""
    source_path = Path(source_dir)
    return [p for p in source_path.iterdir() if p.name.endswith(".tar.gz")]

def extract_flat_fields(lbl_data) -> dict:
    """Extract primitive values that can be cleanly flattened to SQLite."""
    flat = {}
    if not hasattr(lbl_data, 'items'):
        return flat
        
    for k, v in lbl_data.items():
        if isinstance(v, (str, int, float, bool)):
            flat[k] = v
    return flat

def get_field_any_case(data, key: str):
    """Helper to safely get PVL fields which could be nested or None."""
    try:
        if hasattr(data, 'get'):
            val = data.get(key)
            if val is not None:
                return val
            for k in data.keys():
                if str(k).upper() == key.upper():
                    return data[k]
    except Exception:
        pass
    return None

def pass_1_metadata(archive_path: Path):
    """Iterates the archive once sequentially, ingesting LBL metadata into SQLite."""
    print(f"\\n[{archive_path.name}] Pass 1: Scanning metadata...")
    with tarfile.open(archive_path, "r:gz") as tar:
        for member in tqdm(tar, desc="Pass 1 - Scanning Tape"):
            if "GEOMED.LBL" in member.name:
                img_name = member.name.replace(".LBL", ".IMG")
                
                # Resumability check for metadata
                if cache.is_metadata_processed(img_name):
                    continue
                    
                fc = tar.extractfile(member)
                if not fc:
                    continue
                    
                content = fc.read().decode('utf-8', errors='ignore')
                try:
                    lbl_data = pvl.loads(content)
                except Exception as e:
                    cache.record_metadata(archive_path.name, member.name, img_name, False)
                    continue
                    
                target = get_field_any_case(lbl_data, "TARGET_NAME")
                instrument = get_field_any_case(lbl_data, "INSTRUMENT_NAME")
                
                is_target = str(target).upper() == "SATURN" and "ISS" in str(instrument).upper()
                flat = extract_flat_fields(lbl_data) if is_target else None
                
                cache.record_metadata(
                    archive=archive_path.name,
                    lbl_member=member.name,
                    img_member=img_name,
                    is_target=is_target,
                    target_name=str(target),
                    instrument_name=str(instrument),
                    lbl_data=lbl_data,
                    flat_fields=flat
                )

def pass_2_images(archive_path: Path):
    """Iterates the archive a second time sequentially, extracting only approved imagery."""
    wanted_images = set(cache.get_wanted_images(archive_path.name))
    
    if not wanted_images:
        print(f"[{archive_path.name}] Pass 2: No imagery needed matching criteria.")
        return
        
    print(f"[{archive_path.name}] Pass 2: Extracting {len(wanted_images)} target images...")
    
    found_count = 0
    with tarfile.open(archive_path, "r:gz") as tar:
        for member in tqdm(tar, desc="Pass 2 - Extracting Images"):
            if member.name in wanted_images:
                fc = tar.extractfile(member)
                if not fc:
                    continue
                    
                try:
                    img_bytes = io.BytesIO(fc.read())
                    try:
                        vi = VicarImage.from_file(img_bytes)
                    except AttributeError:
                        vi = VicarImage(img_bytes)
                        
                    if hasattr(vi, 'get_2d_array'):
                        arr = vi.get_2d_array()
                    elif hasattr(vi, 'data_2d'):
                        arr = vi.data_2d
                    else:
                        arr = np.asarray(vi)
                except Exception as e:
                    print(f"Failed to load image {member.name}: {e}")
                    cache.update_pickle_path(member.name, "ERROR_DURING_EXTRACTION")
                    continue
                    
                base_name = member.name.split('/')[-1].replace('.IMG', '')
                pkl_name = f"{archive_path.name.replace('.tar.gz', '')}_{base_name}.pkl"
                pkl_path = cache.FILE_CACHE_DIR / pkl_name
                
                with open(pkl_path, "wb") as f:
                    pickle.dump(arr, f)
                    
                cache.update_pickle_path(member.name, str(pkl_path))
                
                found_count += 1
                if found_count >= len(wanted_images):
                    # Optimization: break early if we extracted all targets from the tape
                    break

def process_archive(archive_path: Path):
    """Processes a single archive start to finish."""
    pass_1_metadata(archive_path)
    pass_2_images(archive_path)

def run_pipeline(source_path: str):
    """Main entry point for pipeline."""
    cache.init_cache()
    
    archives = find_archives(source_path)
    print(f"Found {len(archives)} tar.gz archives. Beginning exactly 2-pass streaming pipeline.")
    
    for arch in archives:
        process_archive(arch)
        
    print("\\nPipeline complete!")
