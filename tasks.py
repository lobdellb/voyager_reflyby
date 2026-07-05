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

@task(name="export", pre=[flag_bad_images], help={
    "source": "Centering/alignment source: 'hough', 'cog', 'temporal', 'spring', 'synthesis', or 'synthesis3d'",
    "objective": "Specific objective name for temporal offsets (default: 'signed_gradient')"
})
def export(c, source="hough", objective=None):
    """Export processed images with overlays. Supports hough, cog, temporal, spring, synthesis."""
    from voyager_flyby import pipeline
    if source == "hough":
        pipeline.export_centered_normalized_images_for_display(filename_format="numeric")
    elif source == "cog":
        pipeline.export_cog_centered_images()
    elif source == "temporal":
        obj = objective or "signed_gradient"
        pipeline.export_temporal_stabilized_images(obj)
    elif source == "spring":
        pipeline.export_spring_stabilized_images()
    elif source in ("synthesis", "synthesis3d"):
        pipeline.export_synthesis_images()
    else:
        print(f"Error: Unknown source '{source}'. Must be one of: hough, cog, temporal, spring, synthesis, synthesis3d.")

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
    "source": "Source directory/centering: 'hough', 'cog', 'temporal', 'spring', 'synthesis', or 'synthesis3d'",
    "objective": "Specific objective name for temporal offsets (default: 'signed_gradient')",
    "fps": "Frames per second"
})
def make_video(c, source="hough", objective=None, fps=25):
    """Creates an MP4 video from the exported images of a specific pipeline stage."""
    import datetime
    
    if source == "hough":
        image_dir = "data/cache/display_images_centered_normalized"
    elif source == "cog":
        image_dir = "data/cache/cog_centered_images"
    elif source == "temporal":
        obj = objective or "signed_gradient"
        image_dir = f"data/cache/temporal_stabilized_images_{obj}"
    elif source == "spring":
        image_dir = "data/cache/spring_stabilized_images"
    elif source in ("synthesis", "synthesis3d"):
        image_dir = "data/cache/synthesis_images"
    else:
        print(f"Error: Unknown source '{source}'. Must be one of: hough, cog, temporal, spring, synthesis, synthesis3d.")
        return
        
    if not os.path.isdir(image_dir):
        print(f"Error: Directory {image_dir} does not exist. Run 'inv export --source {source}' first.")
        return
        
    timestamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    output_filename = f"saturn_flyby_{source}_{timestamp}.mp4"
    if source == "temporal":
        output_filename = f"saturn_flyby_temporal_{objective or 'signed_gradient'}_{timestamp}.mp4"
        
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

@task(name="analyze-by-synthesis", pre=[spring_stabilization_task])
def analyze_by_synthesis_task(c, recompute=False, step=1, pass1_only=False):
    """Runs Analysis by Synthesis to refine Saturn center coordinates, radius, and orientation."""
    from voyager_flyby import pipeline
    pipeline.analyze_by_synthesis(recompute=recompute, step=int(step), pass1_only=pass1_only)

@task(name="analyze-by-3d-synthesis", pre=[spring_stabilization_task])
def analyze_by_3d_synthesis_task(c, recompute=False, step=100):
    """Runs Decoupled 3D Analysis by Synthesis utilizing geometry priors."""
    from voyager_flyby import pipeline
    pipeline.analyze_by_3d_synthesis(recompute=recompute, step=int(step))

@task(name="generate-synthesis-examples")
def generate_synthesis_examples(c):
    """Generates a large batch of diverse test renders demonstrating synthesis model parameters."""
    from voyager_flyby.synthesis import render_saturn_model
    from voyager_flyby import config
    from PIL import Image
    import numpy as np
    from pathlib import Path
    import shutil
    
    out_dir = Path("data/synthesis_examples")
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"Generating ~840 synthesis examples under {out_dir}...")
    
    w, h = 400, 400
    R = 80.0
    xc, yc = 200.0, 200.0
    
    inclinations = [0.0, 15.0, 30.0, 45.0, 60.0, 75.0, 85.0]
    rolls = [0.0, 60.0, 120.0, 180.0, 240.0, 300.0]
    azimuths = [-135.0, -45.0, 45.0, 135.0, 180.0]
    phases = [10.0, 30.0, 50.0, 80.0]
    
    index = 0
    for inc in inclinations:
        for roll in rolls:
            for az in azimuths:
                for ph in phases:
                    if index % 5 == 0:
                        tl = float(np.random.randint(0, 120))
                        tr = float(np.random.randint(280, 400))
                        tt = float(np.random.randint(0, 120))
                        tb = float(np.random.randint(280, 400))
                    else:
                        tl, tr, tt, tb = 0.0, 400.0, 0.0, 400.0
                        
                    params = [
                        xc, yc, R,
                        np.radians(inc), np.radians(roll),
                        np.radians(az), np.radians(ph),
                        tl, tr, tt, tb
                    ]
                    img_arr = render_saturn_model(params, w, h, config=config)
                    img_8bit = (np.clip(img_arr, 0.0, 1.0) * 255.0).astype(np.uint8)
                    img = Image.fromarray(img_8bit).convert("RGB")
                    
                    trunc_str = "_trunc" if (index % 5 == 0) else ""
                    filename = f"ex_{index:03d}_inc{int(inc)}_roll{int(roll)}_az{int(az)}_ph{int(ph)}{trunc_str}.jpg"
                    img.save(out_dir / filename, format="JPEG")
                    index += 1
                    
                    if index % 100 == 0:
                        print(f"  - Generated {index} / 840 images...")
                        
    print(f"Successfully generated {index} example renderings.")

@task(name="fetch-geometry", pre=[init_db])
def fetch_geometry_task(c):
    """Fetch OPUS geometry and Horizon trajectories and update the DB."""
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

# --- Backwards-Compatible Thin Wrappers ---

@task(name="export-temporal", pre=[temporal_registration])
def export_temporal(c, objective=None):
    """[Deprecated] Use export --source temporal instead."""
    export(c, source="temporal", objective=objective)

@task(name="export-spring", pre=[spring_stabilization_task])
def export_spring_task(c):
    """[Deprecated] Use export --source spring instead."""
    export(c, source="spring")

@task(name="export-synthesis", pre=[analyze_by_synthesis_task])
def export_synthesis_task(c):
    """[Deprecated] Use export --source synthesis instead."""
    export(c, source="synthesis")

@task(name="make-video-cog")
def make_video_cog(c, fps=25):
    """[Deprecated] Use make-video --source cog instead."""
    make_video(c, source="cog", fps=fps)

@task(name="make-video-temporal")
def make_video_temporal(c, objective="signed_gradient", fps=25):
    """[Deprecated] Use make-video --source temporal instead."""
    make_video(c, source="temporal", objective=objective, fps=fps)

@task(name="make-video-spring")
def make_video_spring_task(c, fps=25):
    """[Deprecated] Use make-video --source spring instead."""
    make_video(c, source="spring", fps=fps)

@task(name="make-video-synthesis")
def make_video_synthesis_task(c, fps=25):
    """[Deprecated] Use make-video --source synthesis instead."""
    make_video(c, source="synthesis", fps=fps)
