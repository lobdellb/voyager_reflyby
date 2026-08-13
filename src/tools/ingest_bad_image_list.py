import json
import argparse
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description="Build a bad-image list from a directory of JPGs.")
    parser.add_argument("source_dir", type=Path, help="Directory containing bad-image JPG files.")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/saturn_bad_images.json"),
        help="Output JSON path.",
    )
    args = parser.parse_args()

    source_dir = args.source_dir
    out_file = args.output

    if not source_dir.exists():
        print(f"Error: {source_dir} not found.")
        return

    bad_images = []
    for filepath in source_dir.glob("*.jpg"):
        base_name = filepath.stem  # e.g. C3252321_GEOMED
        img_name = f"{base_name}.IMG"
        bad_images.append(img_name)

    out_file.parent.mkdir(parents=True, exist_ok=True)
    with open(out_file, "w") as f:
        json.dump(bad_images, f, indent=4)

    print(f"Exported {len(bad_images)} bad image filenames to {out_file}")


if __name__ == "__main__":
    main()
