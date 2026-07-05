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


@task(name="export-synthesis", pre=[analyze_by_synthesis_task])
def export_synthesis_task(c):
    """Export synthesis-aligned images with Saturn body and ring overlays."""
    from voyager_flyby import pipeline
    pipeline.export_synthesis_images()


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
    
    # Grid search sweep parameters: inclination 0 is face-on, near 90 is edge-on
    inclinations = [0.0, 15.0, 30.0, 45.0, 60.0, 75.0, 85.0]
    rolls = [0.0, 60.0, 120.0, 180.0, 240.0, 300.0]
    azimuths = [-135.0, -45.0, 45.0, 135.0, 180.0]
    phases = [10.0, 30.0, 50.0, 80.0]
    
    index = 0
    for inc in inclinations:
        for roll in rolls:
            for az in azimuths:
                for ph in phases:
                    # Apply random truncation bounds to 1 in 5 images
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


@task(name="make-video-synthesis")
def make_video_synthesis_task(c, fps=25):
    """Creates an mp4 from synthesis-aligned images."""
    import datetime
    image_dir = "data/cache/synthesis_images"
    if not os.path.isdir(image_dir):
        print(f"Error: Directory {image_dir} does not exist. Run 'inv export-synthesis' first.")
        return
    timestamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    output_filename = f"saturn_flyby_synthesis_{timestamp}.mp4"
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





