import json
import argparse
import re
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description="Extract Saturn/ring OPUS field labels.")
    parser.add_argument("source", type=Path, help="Path to a JSON or markdown-wrapped JSON file.")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/opus_fields.txt"),
        help="Output path for extracted field labels.",
    )
    args = parser.parse_args()

    text = args.source.read_text()

    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"```json\n(.*?)\n```", text, re.DOTALL)
        if match:
            data = json.loads(match.group(1))
        else:
            data = json.loads(text[text.find("{") :])

    data = data.get("data", data)
    interesting_labels = [
        "phase",
        "incidence",
        "emission",
        "opening",
        "elevation",
        "pole",
        "clock",
        "diameter",
        "distance",
        "resolution",
        "radius",
        "longitude",
        "latitude",
        "center",
    ]
    found = []
    for category, fields in data.items():
        if isinstance(fields, dict):
            for key, value in fields.items():
                label = value.get("label", "").lower()
                if "saturn" in category.lower() or "ring" in category.lower():
                    if any(term in label for term in interesting_labels):
                        found.append((key, value.get("label")))

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w") as f:
        for key, label in found:
            f.write(f"{key}: {label}\n")


if __name__ == "__main__":
    main()
