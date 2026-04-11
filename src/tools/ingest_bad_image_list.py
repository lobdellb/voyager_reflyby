import os
import json
from pathlib import Path

def main():
    source_dir = Path("/home/lobdellb/garbage/saturn_fails")
    out_file = Path("data/saturn_bad_images.json")
    
    if not source_dir.exists():
        print(f"Error: {source_dir} not found.")
        return
        
    bad_images = []
    for filepath in source_dir.glob("*.jpg"):
        base_name = filepath.stem # e.g. C3252321_GEOMED
        img_name = f"{base_name}.IMG"
        bad_images.append(img_name)
        
    out_file.parent.mkdir(parents=True, exist_ok=True)
    with open(out_file, "w") as f:
        json.dump(bad_images, f, indent=4)
        
    print(f"Exported {len(bad_images)} bad image filenames to {out_file}")

if __name__ == "__main__":
    main()
