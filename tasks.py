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

@task
def ingest(c, source="source_files"):
    """Ingest metadata and extract raw imagery from tar.gz archives (Pass 1 & 2)."""
    from voyager_flyby import pipeline
    from voyager_flyby import cache
    cache.init_cache()
    if not pipeline.should_skip_ingest(source):
        archives = pipeline.find_archives(source)
        print(f"Found {len(archives)} tar.gz archives. Beginning exactly 2-pass streaming pipeline.")
        for arch in archives:
            pipeline.process_archive(arch)

@task(name="analyze-flag-bad-images", pre=[ingest])
def analyze_flag_bad_images(c):
    """Flags manually identified bad images in the database based on JSON file."""
    from voyager_flyby import pipeline
    from voyager_flyby import cache
    cache.init_cache()
    pipeline.flag_bad_images()

@task(name="analyze-centering", pre=[analyze_flag_bad_images])
def analyze_centering(c):
    """Run Hough Circle Transform to find Saturn's initial center and radius."""
    from voyager_flyby import pipeline
    from voyager_flyby import cache
    cache.init_cache()
    pipeline.analyze_target_images_centering()

@task(name="analyze-centering-revised", pre=[analyze_centering])
def analyze_centering_revised(c):
    """Run constrained Hough Circle Transform based on learned trajectory model."""
    from voyager_flyby import pipeline
    from voyager_flyby import cache
    cache.init_cache()
    pipeline.analyze_target_images_centering_revised()

@task(name="analyze-histograms", pre=[analyze_centering_revised])
def analyze_histograms(c):
    """Calculate and store 256-bin histograms for Saturn and background regions."""
    from voyager_flyby import pipeline
    from voyager_flyby import cache
    cache.init_cache()
    pipeline.analyze_target_image_histograms()

@task(name="analyze-normalization", pre=[analyze_centering_revised])
def analyze_normalization(c):
    """Compute and store linear contrast normalization parameters for each image."""
    from voyager_flyby import pipeline
    from voyager_flyby import cache
    cache.init_cache()
    pipeline.analyze_image_normalization()

@task(name="analyze-temporal-stabilization", pre=[analyze_centering_revised])
def analyze_temporal_stabilization(c):
    """Run phase correlation over rolling window to stabilize jitter."""
    from voyager_flyby.temporal_centering import run_temporal_stabilization_stage
    from voyager_flyby import cache
    cache.init_cache()
    run_temporal_stabilization_stage()

@task(name="analyze-all", pre=[analyze_histograms, analyze_normalization, analyze_temporal_stabilization])
def analyze_all(c):
    """Run all analysis stages sequentially."""
    pass

@task(name="export-centered-normalized", pre=[analyze_all])
def export_centered_normalized(c, format="numeric"):
    """Export processed, centered, and normalized images for display/video."""
    from voyager_flyby import pipeline
    from voyager_flyby import cache
    cache.init_cache()
    pipeline.export_centered_normalized_images_for_display(filename_format=format)

@task(name="run-pipeline", pre=[export_centered_normalized])
def run_pipeline(c, source="source_files"):
    """Run the entire pipeline: ingest, analyze all, and export."""
    print("\nPipeline complete!")

@task(name="mark-dirty", help={"stage": "Stage to mark dirty", "image": "Specific image to mark dirty, or omit for all"})
def mark_dirty(c, stage, image=None):
    """Explicitly mark an image (or all images) as dirty for a given stage."""
    from voyager_flyby import cache
    cache.init_cache()
    try:
        cache.mark_stage_dirty(stage, image)
        if image:
            print(f"Marked {image} as dirty for {stage}.")
        else:
            print(f"Marked all images as dirty for {stage}.")
    except ValueError as e:
        print(f"Error: {e}")
