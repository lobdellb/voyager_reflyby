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

@task(name="flag-bad-images", pre=[ingest])
def flag_bad_images(c):
    """Flags manually identified bad images in the database based on JSON file."""
    from voyager_flyby import pipeline
    pipeline.flag_bad_images()

@task(name="analyze-centering", pre=[flag_bad_images])
def analyze_centering(c):
    """Run Hough Circle Transform to find Saturn center and radius."""
    from voyager_flyby import pipeline
    pipeline.analyze_target_images_centering()

@task(name="cog-centering", pre=[flag_bad_images])
def cog_centering(c):
    """Compute intensity-weighted centroid (COG) and export COG-centered images."""
    from voyager_flyby import pipeline
    pipeline.compute_image_center_of_gravity()
    pipeline.export_cog_centered_images()

@task(name="temporal-registration", pre=[cog_centering, analyze_centering])
def temporal_registration(c):
    """Run temporal registration over consecutive frame pairs using 5 objective functions."""
    from voyager_flyby import pipeline
    pipeline.estimate_temporal_registration()


@task(name="export", pre=[flag_bad_images])
def export(c, format="numeric"):
    """Export processed images for display/video. Runs after any analysis step."""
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

@task(name="make-video")
def make_video(c, fps=25):
    """Creates an mp4 from exported images."""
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
        f"{output_filename}"
    )
    print(f"\nVideo successfully rendered to {output_filename}")

@task(name="make-video-cog")
def make_video_cog(c, fps=25):
    """Creates an mp4 from COG-centered images."""
    import datetime
    image_dir = "data/cache/cog_centered_images"
    if not os.path.isdir(image_dir):
        print(f"Error: Directory {image_dir} does not exist. Run 'inv cog-centering' first.")
        return
    timestamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    output_filename = f"saturn_flyby_cog_{timestamp}.mp4"
    print(f"Rendering video from {image_dir} at {fps} FPS to {output_filename}...")
    c.run(
        f"ffmpeg -y -framerate {fps} "
        f"-i {image_dir}/frame_%05d.jpg "
        f"-c:v libx264 -crf 17 -pix_fmt yuv420p "
        f"{output_filename}"
    )
    print(f"\nVideo successfully rendered to {output_filename}")


@task(name="export-temporal", pre=[temporal_registration])
def export_temporal(c, objective=None):
    """Export temporally stabilized images for a specific objective, or all objectives if None."""
    from voyager_flyby import pipeline
    objectives = [
        "zscore_intensity",
        "gradient_magnitude",
        "signed_gradient",
        "soft_threshold_mask",
        "softmax_objectness",
        "stacked_fusion",
        "stacked_fusion_v2"
    ]
    if objective:
        if objective not in objectives:
            print(f"Error: Objective '{objective}' not recognized. Must be one of {objectives}")
            return
        pipeline.export_temporal_stabilized_images(objective)
    else:
        for obj in objectives:
            pipeline.export_temporal_stabilized_images(obj)


@task(name="make-video-temporal")
def make_video_temporal(c, objective="signed_gradient", fps=25):
    """Creates an mp4 from temporally stabilized images for a specific objective."""
    import datetime
    image_dir = f"data/cache/temporal_stabilized_images_{objective}"
    if not os.path.isdir(image_dir):
        print(f"Error: Directory {image_dir} does not exist. Run 'inv export-temporal --objective {objective}' first.")
        return
    timestamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    output_filename = f"saturn_flyby_temporal_{objective}_{timestamp}.mp4"
    print(f"Rendering video from {image_dir} at {fps} FPS to {output_filename}...")
    c.run(
        f"ffmpeg -y -framerate {fps} "
        f"-i {image_dir}/frame_%05d.jpg "
        f"-c:v libx264 -crf 17 -pix_fmt yuv420p "
        f"{output_filename}",
        in_stream=False
    )
    print(f"\nVideo successfully rendered to {output_filename}")


@task(name="diagnose-failures", help={"recompute": "Recompute 2-step registration cache"})
def diagnose_failures(c, recompute=False):
    """Run registration failure detection and output diagnostics."""
    recompute_flag = " --recompute" if recompute else ""
    c.run(f"uv run python src/tools/diagnose_failures.py{recompute_flag}", in_stream=False)


@task(name="spring-stabilization", pre=[temporal_registration])
def spring_stabilization_task(c, recompute=False):
    """Compute spring-stabilized center coordinates for all images."""
    from voyager_flyby import pipeline
    pipeline.compute_spring_stabilization(recompute=recompute)


@task(name="export-spring", pre=[spring_stabilization_task])
def export_spring_task(c):
    """Export spring-stabilized images (annotated by default)."""
    from voyager_flyby import pipeline
    pipeline.export_spring_stabilized_images()


@task(name="make-video-spring")
def make_video_spring_task(c, fps=25):
    """Creates an mp4 from spring-stabilized images."""
    import datetime
    image_dir = "data/cache/spring_stabilized_images"
    if not os.path.isdir(image_dir):
        print(f"Error: Directory {image_dir} does not exist. Run 'inv export-spring' first.")
        return
    timestamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    output_filename = f"saturn_flyby_spring_stabilized_{timestamp}.mp4"
    print(f"Rendering video from {image_dir} at {fps} FPS to {output_filename}...")
    c.run(
        f"ffmpeg -y -framerate {fps} "
        f"-i {image_dir}/frame_%05d.jpg "
        f"-c:v libx264 -crf 17 -pix_fmt yuv420p "
        f"{output_filename}",
        in_stream=False
    )
    print(f"\nVideo successfully rendered to {output_filename}")



