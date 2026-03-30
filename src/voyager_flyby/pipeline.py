from voyager_flyby.cache import init_cache

def run_pipeline(source_path: str):
    """
    Placeholder for the main pipeline execution.
    Reads images from the source_path, finds Saturn's center,
    stores the processed image in data/cache/images and
    metadata in SQLite.
    """
    # Ensure cache and DB schema limit are ready
    init_cache()
    
    print(f"Running pipeline on {source_path}")
    print("TODO: implement image reading and feature extraction...")
