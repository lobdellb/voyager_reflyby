import os
from invoke import task
@task
def test(c):
    """Run pytest."""
    c.run("uv run pytest tests/")

@task
def clean(c):
    """Clean cache and pycache."""
    c.run("rm -rf data/cache/*")
    c.run("find . -type d -name '__pycache__' -exec rm -rf {} +")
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
    from voyager_flyby import pipeline
    if not pipeline.should_skip_ingest(source):
        archives = pipeline.find_archives(source)
        print(f"Found {len(archives)} tar.gz archives. Beginning exactly 2-pass streaming pipeline.")
        for arch in archives:
            pipeline.process_archive(arch)

@task(name="analyze-flag-bad-images", pre=[ingest])
def analyze_flag_bad_images(c):
    """Flags manually identified bad images in the database based on JSON file."""
    from voyager_flyby import pipeline
    pipeline.flag_bad_images()

@task(name="analyze-centering", pre=[analyze_flag_bad_images])
def analyze_centering(c):
    """Run unconstrained Hough Circle Transform to collect raw radius data (used to fit the radius model). Not part of the main pipeline — run manually when re-deriving model parameters. See claude_documentation.md: Radius Model Derivation."""
    from voyager_flyby import pipeline
    pipeline.analyze_target_images_centering()

@task(name="analyze-centering-revised", pre=[analyze_flag_bad_images])
def analyze_centering_revised(c):
    """Run constrained Hough Circle Transform based on learned trajectory model."""
    from voyager_flyby import pipeline
    pipeline.analyze_target_images_centering_revised()

@task(name="analyze-histograms", pre=[analyze_centering_revised])
def analyze_histograms(c):
    """Calculate and store 256-bin histograms for Saturn and background regions."""
    from voyager_flyby import pipeline
    pipeline.analyze_target_image_histograms()

@task(name="analyze-normalization", pre=[analyze_centering_revised])
def analyze_normalization(c):
    """Compute and store linear contrast normalization parameters for each image."""
    from voyager_flyby import pipeline
    pipeline.analyze_image_normalization()

@task(name="analyze-temporal-stabilization", pre=[analyze_centering_revised])
def analyze_temporal_stabilization(c):
    """Run phase correlation over rolling window to stabilize jitter."""
    from voyager_flyby.temporal_centering import run_temporal_stabilization_stage
    run_temporal_stabilization_stage()

@task(name="analyze-temporal-normalization", pre=[analyze_temporal_stabilization])
def analyze_temporal_normalization(c):
    """Recompute normalization parameters using temporally-stabilized centers (stage 2.9)."""
    from voyager_flyby import pipeline
    pipeline.analyze_image_normalization_temporal()

@task(name="analyze-all", pre=[analyze_normalization, analyze_temporal_stabilization, analyze_temporal_normalization])
def analyze_all(c):
    """Run all analysis stages sequentially."""
    pass

@task(name="export-hough-centering", pre=[analyze_normalization])
def export_hough_centering(c, format="numeric"):
    """Export images using Hough-only centering (pre-temporal stabilization) for comparison."""
    from voyager_flyby import pipeline
    pipeline.export_hough_centered_images_for_display(filename_format=format)

@task(name="export-centered-normalized", pre=[analyze_all])
def export_centered_normalized(c, format="numeric"):
    """Export processed, centered, and normalized images for display/video."""
    from voyager_flyby import pipeline
    pipeline.export_centered_normalized_images_for_display(filename_format=format)

@task(name="run-pipeline", pre=[export_centered_normalized])
def run_pipeline(c, source="source_files"):
    """Run the entire pipeline: ingest, analyze all, and export."""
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

@task(name="reset-from-centering", pre=[init_db])
def reset_from_centering(c):
    """Delete exported frames and mark all stages from 2.6 (centering-revised) onward as dirty."""
    import shutil
    from voyager_flyby import cache

    for display_dir in [
        "data/cache/display_images_hough",
        "data/cache/display_images_centered_normalized",
    ]:
        if os.path.isdir(display_dir):
            shutil.rmtree(display_dir)
            print(f"Deleted {display_dir}.")
        else:
            print(f"{display_dir} does not exist, skipping.")

    conn = cache.get_db_connection()
    conn.execute("DELETE FROM image_histograms")
    conn.commit()
    conn.close()
    print("Cleared image_histograms table.")

    for stage in [
        "analyze-centering-revised",
        "analyze-histograms",
        "analyze-normalization",
        "analyze-temporal-stabilization",
        "analyze-temporal-normalization",
    ]:
        cache.mark_stage_dirty(stage)
        print(f"Marked all images dirty for {stage}.")

def _make_video(c, image_dir, output_filename, fps):
    import os
    if not os.path.isdir(image_dir):
        print(f"Error: Directory {image_dir} does not exist.")
        return
    print(f"Rendering video from {image_dir} at {fps} FPS to {output_filename}...")
    cmd = (
        f"ffmpeg -y -framerate {fps} "
        f"-i {image_dir}/frame_%05d.jpg "
        f"-c:v libx264 -crf 17 -pix_fmt yuv420p "
        f"{output_filename}"
    )
    c.run(cmd)
    print(f"\nVideo successfully rendered to {output_filename}")

@task(name="make-video-just-hough", pre=[export_hough_centering])
def make_video_just_hough(c, fps=25):
    """Creates an mp4 from Hough-only centered images (pre-temporal stabilization)."""
    import datetime
    timestamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    _make_video(c, "data/cache/display_images_hough", f"saturn_flyby_hough_{timestamp}.mp4", fps)

@task(name="make-video-2phase-stabilized", pre=[export_centered_normalized])
def make_video_2phase_stabilized(c, fps=25):
    """Creates an mp4 from 2-phase stabilized images (Hough + temporal centering)."""
    import datetime
    timestamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    _make_video(c, "data/cache/display_images_centered_normalized", f"saturn_flyby_2phase_{timestamp}.mp4", fps)
