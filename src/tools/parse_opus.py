import json

with open("/home/lobdellb/.gemini/antigravity/brain/78c70446-840b-4d96-8d43-25ca38f19ecf/.system_generated/steps/84/content.md", "r") as f:
    text = f.read()

try:
    data = json.loads(text)
except:
    import re
    match = re.search(r"```json\n(.*?)\n```", text, re.DOTALL)
    if match:
        data = json.loads(match.group(1))
    else:
        # find the first '{'
        data = json.loads(text[text.find("{"):])

data = data.get("data", data)
found = []
for category, fields in data.items():
    if isinstance(fields, dict):
        for k, v in fields.items():
            label = v.get("label", "").lower()
            if "saturn" in category.lower() or "ring" in category.lower():
                if any(x in label for x in ["phase", "incidence", "emission", "opening", "elevation", "pole", "clock", "diameter", "distance", "resolution", "radius", "longitude", "latitude", "center"]):
                    found.append((k, v.get("label")))

with open("data/opus_fields.txt", "w") as f:
    for k, l in found:
        f.write(f"{k}: {l}\n")
