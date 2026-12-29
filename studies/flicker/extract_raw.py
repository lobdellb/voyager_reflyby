"""Stream each archive once and copy the sampled <pid>_RAW.IMG members to scratch.

Archive contents are untrusted: only the bytes of exactly-named members are
read, and they are written under names this script chooses.
"""

import csv
import tarfile
from collections import defaultdict
from pathlib import Path

out = Path("scratch/flicker/raw")
want = defaultdict(set)
for r in csv.DictReader(open(out / "sample.csv")):
    want[r["source_archive"]].add(r["product_id"].removesuffix("_GEOMED"))
for arch, ids in sorted(want.items()):
    todo = {i for i in ids if not (out / f"{i}_RAW.IMG").exists()}
    if not todo:
        continue
    with tarfile.open(Path("source_files") / arch, "r|gz") as tf:
        for m in tf:
            name = m.name.rsplit("/", 1)[-1]
            if m.isfile() and name.endswith("_RAW.IMG") and name[: -len("_RAW.IMG")] in todo:
                (out / name).write_bytes(tf.extractfile(m).read())
                todo.discard(name[: -len("_RAW.IMG")])
                if not todo:
                    break
    print(f"{arch}: missing {sorted(todo)}" if todo else f"{arch}: ok", flush=True)
