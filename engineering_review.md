# Engineering Review

*Updated 2026-05-31 to reflect post-refactor state. Stages 2.6–2.9, temporal stabilization, flaw detection, normalization, and the analysis notebooks have all been removed. This document tracks only what applies to the current codebase.*

---

## Open Issues

### 1. `lbl_data` JSON column is dead storage

`image_metadata.lbl_data` stores a JSON-encoded copy of the full PVL label. It is never queried — all downstream code reads the individual flat columns (e.g., `START_TIME`, `instrument_name`). The raw JSON blob wastes space but provides no value. `sync_schema` cannot drop it automatically because SQLite's `ALTER TABLE` only supports `ADD COLUMN`; a manual table rebuild would be needed to remove it from existing databases.

---

### 2. `get_images` exposes raw SQL as its interface

The function signature accepts `where_clause`, `joins`, and `order_by` as raw SQL strings. This is a leaky abstraction — callers must know the table aliases (`m.`, `a.`) and join structure. Named query functions per use case would be safer, but this is a larger refactor.

---

### 3. `should_skip_ingest` fetches all rows for a binary question

```python
if any(cache.get_images(filters.FILTER_MISSING_PICKLES, select="1")):
```

`get_images` uses `fetchall()`, materializing the entire result set just to check if any rows exist. Should use `SELECT 1 ... LIMIT 1` via a dedicated cache function.

---

### 4. `cache.py` module-level globals

`DB_PATH` and `FILE_CACHE_DIR` are module-level constants. Tests patch them via `monkeypatch.setattr`. This works correctly today — all tests import `cache` after monkeypatching — but requires discipline to maintain. Any code that captures these at import time would get the real path.

---

### 5. Stage functions mix orchestration and computation

`analyze_target_images_centering` mixes DB queries, file I/O, and CV computation. The Hough detection logic can't be tested without a real DB and pickle files. Extracting a pure `detect_saturn_center(arr) -> (cx, cy, r) | None` would make the hard part independently testable.

---

### 6. Hough centering has no unit tests

No tests verify that the Hough detection produces correct results on synthetic data. The radius model formula is also untested.

---

### 7. `extract_flat_fields` imports inside a loop

`import json` and `from voyager_flyby.cache import PVLJSONEncoder` are inside the `elif isinstance(v, (list, tuple, set))` branch. Python caches these after the first call so there's no real performance impact, but it's nonstandard.

---

### 8. `get_field_any_case` swallows all exceptions

The broad `except Exception: pass` will hide unexpected errors from callers as a silent `None` return.

---

## Resolved (no longer applicable)

Items 1–23 from the previous engineering review are either fully fixed or the relevant code has been deleted. The removed subsystems (stages 2.6–2.9, temporal stabilization, flaw detection, normalization, analysis notebooks) took most of the open issues with them.
