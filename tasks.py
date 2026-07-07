import os
from invoke import task

@task
def test(c):
    """Run pytest."""
    c.run("uv run pytest tests/", in_stream=False)

@task
def clean(c):
    """Clean cache and pycache."""
    c.run("rm -rf data/cache/*", in_stream=False)
    c.run("find . -type d -name '__pycache__' -exec rm -rf {} +", in_stream=False)
    print("Cleaned cache.")

@task
def init_db(c):
    """Initialize the cache database."""
    from voyager_flyby import cache
    cache.init_cache()
    print("Database and cache directories initialized.")

@task(pre=[init_db])
def ingest(c, source="source_files"):
    """Ingest metadata and extract raw imagery from tar.gz archives (Pass 1 & 2)."""
    from voyager_flyby import pipeline, stages, cache
    if not pipeline.should_skip_ingest(source):
        archives = pipeline.find_archives(source)
        print(f"Found {len(archives)} tar.gz archives. Beginning exactly 2-pass streaming pipeline.")
        for arch in archives:
            pipeline.process_archive(arch)
    stages.mark_stage_complete(cache.DB_PATH, "ingest")
    print("Marked stage 'ingest' as complete.")

@task(name="flag-bad-images", pre=[ingest])
def flag_bad_images(c):
    """Flags manually identified bad images in the database based on JSON file."""
    from voyager_flyby import pipeline
    pipeline.flag_bad_images()

@task(name="export", pre=[flag_bad_images], help={
    "format": "Filename format: 'numeric' (frame_00000.jpg) or 'original' (VGISS product ID)"
})
def export(c, format="numeric"):
    """Export processed images for display. Centers on frame center and applies contrast normalization."""
    from voyager_flyby import pipeline
    pipeline.export_centered_normalized_images_for_display(filename_format=format)

@task(name="run-pipeline", pre=[export])
def run_pipeline(c, source="source_files"):
    """Run the entire pipeline: ingest, flag bad images, and export."""
    print("\nPipeline complete!")

@task(name="mark-dirty", pre=[init_db], help={"stage": "Stage to mark dirty", "image": "Specific image to mark dirty, or omit for all"})
def mark_dirty(c, stage, image=None):
    """Explicitly mark an image (or all images) as dirty for a given stage."""
    from voyager_flyby import cache
    try:
        cache.mark_stage_dirty(stage, image)
        if image:
            print(f"Marked {image} as dirty for {stage}.")
        else:
            print(f"Marked all images as dirty for {stage}.")
    except ValueError as e:
        print(f"Error: {e}")

@task(name="make-video", help={
    "fps": "Frames per second"
})
def make_video(c, fps=25):
    """Creates an MP4 video from the exported display images."""
    import datetime
    
    image_dir = "data/cache/display_images_centered_normalized"
    if not os.path.isdir(image_dir):
        print(f"Error: Directory {image_dir} does not exist. Run 'inv export' first.")
        return
        
    timestamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    output_filename = f"saturn_flyby_{timestamp}.mp4"
        
    print(f"Rendering video from {image_dir} at {fps} FPS to {output_filename}...")
    c.run(
        f"ffmpeg -y -framerate {fps} "
        f"-i {image_dir}/frame_%05d.jpg "
        f"-c:v libx264 -crf 17 -pix_fmt yuv420p "
        f"{output_filename}",
        in_stream=False
    )
    print(f"\nVideo successfully rendered to {output_filename}")

@task(name="fetch-geometry", pre=[init_db])
def fetch_geometry_task(c):
    """Fetch OPUS geometry and Horizons trajectories and update the DB."""
    print("Step 1/4: Importing metadata from OPUS API...")
    c.run("uv run python src/tools/voyager_geometry.py import-opus", in_stream=False)
    print("\nStep 2/4: Interpolating missing geometry fields...")
    c.run("uv run python src/tools/voyager_geometry.py interpolate-geometry", in_stream=False)
    print("\nStep 3/4: Importing spacecraft trajectory from JPL Horizons...")
    c.run("uv run python src/tools/voyager_geometry.py import-spacecraft-trajectory", in_stream=False)
    print("\nStep 4/4: Interpolating trajectory onto image timestamps...")
    c.run("uv run python src/tools/voyager_geometry.py interpolate-spacecraft-trajectory", in_stream=False)
    print("\nSummary of imported geometry:")
    c.run("uv run python src/tools/voyager_geometry.py summarize", in_stream=False)

@task(name="pipeline-status")
def pipeline_status_task(c):
    """Print the completion status of all pipeline stages."""
    from voyager_flyby import cache, stages
    status_list = stages.get_pipeline_status(cache.DB_PATH)
    print("\nVoyager Saturn Geometry Pipeline Status:")
    print("=" * 60)
    for s in status_list:
        status_symbol = "[x]" if s["status"] == "SUCCESS" else "[ ]"
        status_text = s["status"]
        runnable_text = " (Ready)" if s["runnable"] else ""
        if s["status"] == "CORRUPT/MISSING":
            status_symbol = "[!]"
        print(f"{status_symbol} {s['display_name']} ({s['name']})")
        print(f"    Status: {status_text}{runnable_text}")
        if s["predecessors"]:
            print(f"    Predecessors: {', '.join(s['predecessors'])}")
        print("-" * 60)
