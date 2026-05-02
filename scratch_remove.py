with open("src/voyager_flyby/pipeline.py", "r") as f:
    content = f.read()

import re

# Remove the run_pipeline function
content = re.sub(r'def run_pipeline\(.*?Pipeline complete!"\)', '', content, flags=re.DOTALL)

# Remove the import of run_temporal_stabilization_stage if present
content = content.replace("from voyager_flyby.temporal_centering import run_temporal_stabilization_stage\n", "")

with open("src/voyager_flyby/pipeline.py", "w") as f:
    f.write(content)

