"""One-shot: copy `images` and `image_geometry` rows from the stale DB into the
live pipeline DB, preserving image_id so the FK relationship stays valid.

Stale DB: data/voyager_cache.___sqlite     (where the OPUS importer wrote data)
Live  DB: data/cache/voyager_cache.sqlite  (what the pipeline reads/writes)

After this, the stale DB can be deleted.
"""
import sqlite3
import sys
from pathlib import Path

STALE = Path("data/voyager_cache.___sqlite")
LIVE = Path("data/cache/voyager_cache.sqlite")

assert STALE.exists(), f"Stale DB not found: {STALE}"
assert LIVE.exists(), f"Live DB not found: {LIVE}"

conn = sqlite3.connect(str(LIVE))
conn.execute(f"ATTACH DATABASE '{STALE}' AS stale")

# Pre-checks
def count(db_prefix, tbl):
    return conn.execute(f"SELECT COUNT(*) FROM {db_prefix}.{tbl}").fetchone()[0]

print("Before:")
print(f"  stale.images          : {count('stale', 'images')}")
print(f"  stale.image_geometry  : {count('stale', 'image_geometry')}")
print(f"  main.images           : {count('main', 'images')}")
print(f"  main.image_geometry   : {count('main', 'image_geometry')}")

if count("main", "images") > 0 or count("main", "image_geometry") > 0:
    print("REFUSING TO RUN: live DB already has rows in these tables.", file=sys.stderr)
    sys.exit(2)

with conn:
    # Copy images first (parent). Explicit column list to be robust to ordering.
    img_cols = [r[1] for r in conn.execute("PRAGMA table_info(images)").fetchall()]
    cols_sql = ", ".join(f'"{c}"' for c in img_cols)
    conn.execute(
        f"INSERT INTO main.images ({cols_sql}) SELECT {cols_sql} FROM stale.images"
    )

    geom_cols = [r[1] for r in conn.execute("PRAGMA table_info(image_geometry)").fetchall()]
    cols_sql = ", ".join(f'"{c}"' for c in geom_cols)
    conn.execute(
        f"INSERT INTO main.image_geometry ({cols_sql}) SELECT {cols_sql} FROM stale.image_geometry"
    )

print("\nAfter:")
print(f"  main.images           : {count('main', 'images')}")
print(f"  main.image_geometry   : {count('main', 'image_geometry')}")

# Sanity: spot-check a few image_ids round-trip
stale_sample = conn.execute(
    "SELECT image_id, file_path, opus_id FROM stale.images ORDER BY image_id LIMIT 3"
).fetchall()
print("\nSpot-check (first 3 image_ids):")
for image_id, file_path, opus_id in stale_sample:
    live = conn.execute(
        "SELECT file_path, opus_id FROM main.images WHERE image_id = ?", (image_id,)
    ).fetchone()
    geom_n = conn.execute(
        "SELECT COUNT(*) FROM main.image_geometry WHERE image_id = ?", (image_id,)
    ).fetchone()[0]
    print(f"  id={image_id}: stale file={file_path}, opus={opus_id}")
    print(f"             live  file={live[0]}, opus={live[1]}, geometry rows={geom_n}")
    assert live[0] == file_path, "file_path mismatch!"
    assert live[1] == opus_id, "opus_id mismatch!"

# Verify row counts match exactly
assert count("main", "images") == count("stale", "images"), "images row count mismatch"
assert count("main", "image_geometry") == count("stale", "image_geometry"), "geometry row count mismatch"

print("\nOK — counts match and spot-checks pass.")
conn.close()
