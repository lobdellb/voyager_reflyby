#!/bin/bash
# Script to render Voyager Saturn flyby frames into a video

IMAGE_DIR="data/cache/display_images_centered_normalized"
OUTPUT="saturn_flyby_normalized_stablized_wa.mp4"
FPS=25

if [ ! -d "$IMAGE_DIR" ]; then
    echo "Error: Directory $IMAGE_DIR does not exist. Please run the pipeline stage to export normalized images first."
    exit 1
fi

echo "Rendering video from $IMAGE_DIR at $FPS FPS..."

# -y: overwrite output
# -framerate: input framerate
# -i: input files
# -c:v libx264: encoding format
# -crf 17: high quality, virtually lossless visually
# -pix_fmt yuv420p: Ensure format is compatible across most players
ffmpeg -y -framerate "$FPS" -i "$IMAGE_DIR/frame_%05d.jpg" \
    -c:v libx264 -crf 17 -pix_fmt yuv420p \
    "$OUTPUT"

if [ $? -eq 0 ]; then
    echo "Video successfully rendered to $OUTPUT"
else
    echo "Error rendering video."
    exit 1
fi
