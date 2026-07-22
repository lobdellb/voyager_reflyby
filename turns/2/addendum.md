# Turn 2 Addendum: Restrict Ingest to DATA GEOMED Products

## Problem discovered against the real archive

The original ingest specification said to parse every `.LBL` member and then
filter products to names ending in `_GEOMED`. The real PDS archives contain
several related members for each observation, for example:

```text
VGISS_5102/BROWSE/C15000XX/C1500055_CALIB.LBL
VGISS_5102/BROWSE/C15000XX/C1500055_GEOMED.LBL
VGISS_5102/DATA/C15000XX/C1500055_CALIB.LBL
VGISS_5102/DATA/C15000XX/C1500055_GEOMED.LBL
VGISS_5102/DATA/C15000XX/C1500055_GEOMED.IMG
```

The labels under `BROWSE/` describe JPEG preview products. They do not have the
same required PVL metadata as the image labels under `DATA/`; in particular,
some lack `PRODUCT_ID` and `INSTRUMENT_NAME`. Non-GEOMED labels such as
`*_CALIB.LBL` can also omit fields required by the GEOMED ingest schema.

Requiring those fields before excluding the unrelated label caused ingest to
fail on valid archives. The first observed failure was:

```text
VGISS_5102/BROWSE/C15000XX/C1500055_CALIB.LBL:
missing required PVL field INSTRUMENT_NAME
```

After filtering CALIB labels earlier, the BROWSE GEOMED label exposed the same
underlying issue by lacking `PRODUCT_ID`.

## Corrected ingest rule

Ingest Pass 1 considers only archive members that satisfy all of these structural
conditions:

1. The member is a regular file.
2. Its extension is `.LBL` (case-insensitive).
3. Its archive path contains a `DATA` directory component (case-insensitive).
4. Its filename stem ends in `_GEOMED`.

Only after those checks does ingest extract and parse the PVL label. The parsed
label must still meet all existing requirements:

- `PRODUCT_ID` is present and its stem ends in `_GEOMED`.
- `INSTRUMENT_NAME` is one of the configured Voyager ISS narrow- or wide-angle
  identifiers.
- Every other field required by `image_metadata` is present and valid.

An accepted label's `^IMAGE` reference, falling back to `PRODUCT_ID`, identifies
the matching `.IMG` member. Pass 2 decodes that VICAR image. BROWSE JPEGs and all
CALIB, CLEANED, RAW, GEOMA, and RESLOC products are ignored.

This is filtering, not relaxed validation: a malformed or incomplete
`DATA/..._GEOMED.LBL`, a missing matching `.IMG`, or an invalid VICAR image still
fails the ingest stage with archive/member context.

## Verification

The synthetic mini-volume now includes:

- BROWSE GEOMED labels without `PRODUCT_ID` or instrument metadata.
- A non-GEOMED DATA label without instrument metadata.
- Valid DATA GEOMED labels and matching VICAR images.

The regression suite verifies that only the DATA GEOMED products enter
`image_metadata`. The corrected label scanner also completes against the real
`VGISS_5102.tar.gz` archive without the missing-field failure.


## Unknown observation times

A subsequent real-archive run found a GEOMED ISS product with the PDS unknown
value sentinel in every observation-time field:

```text
PRODUCT_ID          = "C2783018_GEOMED.IMG"
TARGET_NAME         = "DARK"
IMAGE_TIME          = "UNK"
START_TIME          = "UNK"
STOP_TIME           = "UNK"
EARTH_RECEIVED_TIME = 1980-03-20T21:42:23
NOTE                = "Dark current calibration."
```

`EARTH_RECEIVED_TIME` is not an observation time; it records when data reached
Earth. Substituting it would place the image at a fabricated point in the
spacecraft timeline. Keeping a NULL `image_time` would also violate the ingest
schema and the ordering/geometry contract used by later stages.

Ingest therefore treats the explicit PVL value `IMAGE_TIME = "UNK"` as an
unusable product and skips it before decoding its `.IMG`. It logs a warning with
the `product_id` so the exclusion remains visible:

```text
skipping C2783018_GEOMED.IMG because IMAGE_TIME is UNK
```

This exception is deliberately narrow. Other missing or malformed image times
remain fatal ingest errors rather than being silently discarded or replaced with
another timestamp. A regression product representing a DARK GEOMED image with an
unknown time is included in the synthetic mini-volume, and the tests verify that
it is skipped while valid DATA GEOMED products continue through ingest.

A complete DATA GEOMED label scan of `VGISS_6101.tar.gz` found nine products
using the `UNK` sentinel. All nine were skipped with warnings, and the remainder
of that archive's labels passed ingest metadata validation.


## One malformed GEOMED raster

A later ingest run failed on this product:

```text
VGISS_6113/DATA/C34976XX/C3497646_GEOMED.IMG
```

The detached PDS label identifies it as a geometrically corrected image and
declares `LINES = 1000` and `LINE_SAMPLES = 1000`. The volume's own
`DOCUMENT/PROCESSING.TXT` also says that the GEOMA step reprojects every calibrated
image onto a new 1000x1000 pixel grid. This is the expected GEOMED contract and
agrees with the pipeline's common-size requirement.

The image file contradicts both sources. Its embedded VICAR system label declares:

```text
FORMAT='HALF'  RECSIZE=1600  NL=800  NS=800  N1=800  N2=800
```

The member is 1,283,200 bytes, exactly enough for its 3,200-byte VICAR label and
an 800x800 two-byte raster. It is therefore an internally consistent 800x800
VICAR image, not a truncated 1000x1000 file. Its VICAR history contains a `GEOMA`
task, and its bytes differ from the corresponding 800x800 CALIB product, so some
geometric processing did occur; it was simply emitted on the wrong-size grid.
The observation targets IAPETUS rather than SATURN.

A member-size census of all 22 available source archives (`VGISS_5102` and
`VGISS_6101` through `VGISS_6121`) examined 17,365 DATA GEOMED image members.
Exactly 17,364 have payload sizes consistent with 1000x1000 HALF rasters. This
product is the only 800x800 exception. `VGISS_6113/ERRATA.TXT` does not list it.
The evidence therefore indicates an undisclosed archive-production defect, not
an alternate GEOMED format or a general property of edit mode `1:2` or scan mode
`5:1`.

Padding this image was rejected as a repair. Padding cannot reconstruct the
documented 1000x1000 reprojection, and treating the result as an ordinary GEOMED
image would conceal a data-quality problem. Instead, known source defects are
listed in `data/inputs/ingest_exclusions.json`, a JSON object mapping exact
`product_id` values to non-empty reasons. Ingest loads this file before scanning
archives, warns with the recorded reason, and omits matching products before
metadata validation or image decoding. `C3497646_GEOMED.IMG` is the first entry.

This is a narrow exception mechanism, not relaxed raster validation. Products not
listed in the curated file must still decode to float32 with the configured
1000x1000 source shape; any other dimension or dtype deviation remains fatal.
Tests verify that exclusions happen before required metadata is read and that the
configuration rejects malformed entries without reasons.
