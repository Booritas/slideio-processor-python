# Bindings for `measure.texture` — short design

Date 2027-01-02. Follow-up to the library's roadmap 3.1 per-object half (library main e7eb7b7,
design `extern/slideio-processor/docs/superpowers/specs/2027-01-01-texture-measurements-design.md`).

## Intent

Make the library's new catalog operation `measure.texture` (Haralick, LBP, entropy and local
standard deviation per object of an existing layer) available and documented from Python.

## What exists

The bindings have no Python wrapper per native pipeline operation: a stage names a catalog
operation in its `PipelineSpec`, binds the measured layer through `reads_layers_as_raster`
with `LayerRasterContent.OBJECT_ANCHOR`, and lists it in `annotates_layers`. The catalog test
compares against the registry, so a thirty-seventh operation breaks nothing. `measure.intensity`
is mentioned in the README only; no test exercises a measuring stage.

## Approaches

- **Pin bump, tests and README (chosen).** No Python code change: the operation is reachable
  by name. The tests prove it from Python and the README says how.
- **A typed helper (`PipelineSpec.measure_texture(...)`).** No precedent: pixel and segment
  operations are named with keyword parameters; a helper for one operation would be an odd one
  out. Not built.

## Design

1. `extern/slideio-processor` → e7eb7b7 (`git submodule update` first: the checkout is stale at
   45a4a81 against the pin 6b31f22); `scripts/check_pins.py` passes.
2. `tests/test_catalog.py`: `describe("measure.texture")` has `kind` "operation" (as the other
   pipeline operations report it) and the nine properties `objects`, `features`, `levels`,
   `rangeMin`, `rangeMax`, `distancesPx`, `windowPx`, `maximumObjectSizePx`, `prefix`, with
   defaults `"Haralick,LocalBinaryPatterns,Entropy,LocalStdDev"`, 8, `"1"`, 5, 256, `""` and no
   default on `rangeMin`/`rangeMax`.
3. `tests/test_object_stages.py` (or a new `tests/test_measure_stage.py`): on `nuclei_workspace`
   a stage "texture" with the chain `pixel.colour_convert` (Rgb → Grey) then `measure.texture`
   (`objects="objects"`, `maximumObjectSizePx=100`, `prefix="tex"`, all four features, default
   levels), `reads_layers_as_raster={"objects": ("nuclei", OBJECT_ANCHOR)}`,
   `annotates_layers=("nuclei",)`; run it. The blob slide's nine discs are uniform, so the
   asserted figures are exact: mean `tex.texture.0.entropy` 0, `tex.texture.0.localStdDev` 0,
   `tex.texture.0.lbp.8` 1 (and `lbp.0` 0), `tex.texture.0.haralick.1.contrast` 0,
   `tex.texture.0.haralick.1.angularSecondMoment` 1, each measured on 9 objects through
   `summary(..., asserted_by="texture")`; `tex.texture.0.haralick.1.correlation` is measured on
   0 objects (undefined on a uniform object, left out).
4. `README.md`: a bullet beside the integrated-intensity note: `measure.texture` measures
   texture under the objects of another layer (bound as `OBJECT_ANCHOR`, the stage annotating
   that layer): `texture.<p>.haralick.<d>.<stat>` (thirteen statistics per distance, the four
   directions averaged), `texture.<p>.lbp.<0..9>`, `texture.<p>.entropy`,
   `texture.<p>.localStdDev`; grey levels quantised per object unless `rangeMin`/`rangeMax`
   are given; the design's pointer.

Non-goals: a typed helper; the texture planes (a library design first); an example script.
