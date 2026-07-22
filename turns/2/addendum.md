# Turn 2 Addendum: Handling Unknown Metadata Values

This addendum documents the resolution of ingest failures caused by unexpected placeholder values in raw PVL labels.

## The Issue

During the ingestion of raw volume archives (specifically `VGISS_6101.tar.gz`), the ingest process crashed with a `RuntimeError` due to a parsing exception:
```
invalid IMAGE_TIME: 'UNK'
```

In the Planetary Data System (PDS) specifications, `'UNK'` is a standard placeholder representing an unknown value. The custom PVL datetime parser was not configured to handle this string and failed to parse it as a valid date.

## Why the Initial Fix Was Bypassed

Initially, we added `"UNK"` to the list of checked null placeholders at the end of the `parse_pvl_value` function:
```python
    if val_str in ("N/A", "NULL", "NONE"): # updated to include "UNK"
        return None
```
However, this check was bypassed because `IMAGE_TIME` in the LBL file was quoted, i.e., `IMAGE_TIME = 'UNK'`.

In the original `parse_pvl_value` implementation:
1. Quoted strings were matched by the first block in the function:
   ```python
   if (val_str.startswith('"') and val_str.endswith('"')) or (
       val_str.startswith("'") and val_str.endswith("'")
   ):
       return val_str[1:-1]
   ```
2. This returned the string `"UNK"` early, bypassing the null placeholder check at the bottom of the function.
3. In `ingest.py`, `image_time` was therefore received as the string `"UNK"`. Since it was a string, it went into the fallback block:
   ```python
   if isinstance(image_time, str):
       image_time = parse_pvl_datetime(image_time)
   ```
4. `parse_pvl_datetime` attempted to parse `"UNK"` as an ISO or DOY date-time string, resulting in the reported `ValueError: Unknown datetime format: UNK`.

---

## Resolution

We implemented a more robust, multi-layered fix to prevent this issue from occurring under any circumstances:

### 1. In-place Quote Stripping in `parse_pvl_value`
We modified `parse_pvl_value` in [pvl.py](file:///home/lobdellb/repos/voyager_flyby4_2_gemini/src/voyager_flyby/io/pvl.py) to strip quotes in-place rather than returning early:
```python
    # Handle quoted strings
    if (val_str.startswith('"') and val_str.endswith('"')) or (
        val_str.startswith("'") and val_str.endswith("'")
    ):
        val_str = val_str[1:-1].strip()
```

### 2. Immediate Placeholder Check
Right after quote stripping, we check if the string matches any null placeholders and return `None` immediately:
```python
    # If it is a null placeholder, return None immediately
    if val_str.upper() in ("N/A", "NULL", "NONE", "UNK", "UNKNOWN"):
        return None
```
This ensures that both quoted (`'UNK'`) and unquoted (`UNK`) values are correctly parsed as `None`.

### 3. Defensive Check in `parse_pvl_datetime`
We changed the signature of `parse_pvl_datetime` to return `Optional[datetime.datetime]`, checking for null placeholders at the start of the function as a second layer of defense:
```python
def parse_pvl_datetime(s: str) -> Optional[datetime.datetime]:
    s = s.strip().rstrip("Z")
    if s.upper() in ("N/A", "NULL", "NONE", "UNK", "UNKNOWN"):
        return None
```

### 4. Verification & Testing
- Added unit tests in [test_io.py](file:///home/lobdellb/repos/voyager_flyby4_2_gemini/tests/test_io.py) verifying that both `"UNK"`, `"unk"`, and quoted variants like `"'UNK'"` and `'"UNK"'` all parse to `None` correctly.
- Ran the test suite via `uv run pytest` and verified all tests pass successfully.
