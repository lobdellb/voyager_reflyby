# The rare filters: CH4_U, CH4_JS and SODIUM

Side investigation, not part of turn 8's build. Recorded because it is real
findings about the dataset and lives nowhere else.

**Question asked:** why are there so few CH4_JS / CH4_U / SODIUM frames, why were
they used when they were used, and what were they meant to discover?

## What the data shows (measured)

All three are **wide-angle only** — the narrow-angle filter wheel did not carry
them.

**CH4_U and SODIUM were a single designed campaign**, not scattered usage:

```
02:24  SODIUM  15.36s      21 pairs, strictly alternating, 10 min apart,
02:34  CH4_U    3.84s      repeating every 26 min, over 9.65 hours
03:02  SODIUM  15.36s      on 1980-11-11 -- the day before closest approach
03:12  CH4_U    3.84s
```

- Sub-spacecraft longitude swept **325°**, against Saturn's rotation period of
  **10.66 h**. Essentially one full rotation.
- Distance (2.8 → 2.2 Mkm), phase (16°) and ring opening (4.7°) held nearly
  constant, so the only variable is which longitude is being viewed.
- Far enough out that Saturn still fitted the wide-angle field for a whole
  rotation; near enough for resolution.

**CH4_JS is different**: 279 frames over three weeks (1980-10-25 → 11-17),
appearing inside routine colour sequences — the labels' own notes say
"Routine multispectral longitude coverage", "2×2 hemispheric mosaic". It rode
along as one channel of the standard mosaics rather than being its own campaign,
which is why it has ten times as many frames.

Targets: CH4_JS covers Saturn (251), Titan (21) and dark-current calibration (7);
CH4_U and SODIUM are Saturn only.

## What the archive documents

From `DOCUMENT/FILTERS/` in any volume (citing Danielson et al., *Radiometric
Performance of the Voyager Cameras*, JGR **86**, 8683–8689, 1981):

| filter | passband | width | type |
|---|---|---|---|
| CH4_U | 0.536–0.546 µm | 10 nm | interference, "Methane – U" |
| SODIUM | 0.588–0.590 µm | **2 nm** | interference, "Sodium-D" |
| CH4_JS | 0.614–0.624 µm | 10 nm | interference, "Methane – JS" |

The sodium filter is five times narrower than the others — a filter built to
isolate one emission line, which is why its exposures are 15.36 s, the longest
the camera offered, against 3.84 s for CH4_U.

**The archive documents the instrument, not the intent.** The NOTE fields on the
CH4_U and SODIUM frames are empty.

## What external sources say

- The sodium filter was **designed for Jupiter** — to catch the Io sodium
  cloud's D-lines at 589.0 / 589.6 nm. Its use at Saturn is a repurposing.
- Methane-band imaging works because reflective aerosols must sit *above* most of
  the absorbing gas to be seen, so it probes upper-troposphere haze altitude
  rather than colour. Two bands of different strength give two sensing depths.

## Inference — NOT verified

The interleaving suggests the sodium filter was not looking for sodium at all.
Methane band-depth photometry needs a **continuum reference** at a nearby
wavelength free of methane absorption, and 589 nm sits between the two methane
bands. A weak methane band (541 nm) paired with a narrow continuum ten minutes
later, repeated through a full rotation, has the shape of a longitude-resolved
map of haze altitude above the clouds.

This is a hypothesis fitted to the observing pattern, not something found stated
anywhere. **To confirm:** Smith et al., *Encounter with Saturn: Voyager 1 Imaging
Science Results*, Science **212**, 163–191 (1981) — the imaging team's own
account. Paywalled; not read.

## Sources

- `DOCUMENT/FILTERS/VG1_WA_{CH4U,CH4JS,SODIUM}.HTM` in any VGISS volume
- https://pds-rings.seti.org/voyager/iss/inst_cat_wa1.html
- https://www.science.org/doi/10.1126/science.212.4491.163
