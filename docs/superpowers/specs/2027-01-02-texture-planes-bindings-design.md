# Bindings for `pixel.texture` — short design

Date 2027-01-02. Follow-up to the library's roadmap 3.1 per-tile half (library main 5f3455c,
design `extern/slideio-processor/docs/superpowers/specs/2027-01-02-texture-planes-design.md`,
page `docs/algorithms/texture-planes.md`).

## Intent

Make the library's new catalog operation `pixel.texture` (full-resolution texture planes —
Haralick statistics, LBP fractions, entropy, local standard deviation — over a square window at
every pixel) reachable, proven and documented from Python.

## What exists

A stage names a catalog operation in its `PipelineSpec` with keyword parameters; a tile stage
stores its planes through `writes_raster` into a raster declared with
`ws.declare_raster(name, dtype, planes=N)`, and `ws.read_raster(name, rect=...)` returns a
`RasterBlock` whose `samples` are `(planes, rows, cols)` for several planes. The catalog test
compares against the registry, so a thirty-eighth operation breaks nothing. `measure.texture`
(the per-object half) is already bound the same way (design
`2027-01-02-texture-bindings-design.md`).

## Approaches

- **Pin bump, tests and README (chosen).** No Python code change: the operation is reachable
  by name; the tests prove it and the README says how, as for `measure.texture`.
- **A typed helper.** No precedent for one operation; not built.

## Design

1. `extern/slideio-processor` → 5f3455c; `scripts/check_pins.py` passes.
2. `tests/test_catalog.py`: `describe("pixel.texture")` has `kind` "operation" and the six
   properties `features`, `levels`, `rangeMin`, `rangeMax`, `distancesPx`, `windowPx` with
   defaults `"haralick.contrast,haralick.inverseDifferenceMoment,haralick.angularSecondMoment,haralick.entropy,entropy,localStdDev"`,
   8, `"1"`, 15 and no default on `rangeMin`/`rangeMax`.
3. `tests/test_measure_stage.py` (the texture module): on `nuclei_workspace`, raster "texture"
   declared `float32` with 6 planes; stage "planes" with the chain `pixel.colour_convert`
   (Rgb → Grey) then `pixel.texture` with `rangeMin=0`, `rangeMax=255` (the conversion writes
   Float32, which has no default range) and otherwise defaults, `writes_raster="texture"`; run
   it; `read_raster("texture")` returns `(6, 600, 600)` float32. Figures: at a background pixel
   far from every disc, say (200, 200) (about 101 px from the nearest disc edge; window 15), the six
   planes read exactly `(1, 0, 1, 0, 0, 0)` (angular second moment, contrast, inverse
   difference moment, Haralick entropy, entropy, local standard deviation); at the right edge of
   the first disc, (140, 100), `contrast > 0` and `localStdDev > 0`. A stage with
   `pixel.texture` after the grey conversion but without a range is refused at run with a
   message naming Float32, `rangeMin` and `rangeMax` (the library refuses at the first tile).
4. `README.md`: a bullet after the "Texture" one: `pixel.texture` writes texture planes into the
   stage's raster (as many planes as `features` selects — `haralick` and `lbp` select whole
   families — in the library's canonical order; declare the raster with that many planes,
   `float32`); the default six; the words
   `haralick`/`lbp` for all thirteen statistics and all ten bins (`haralick,lbp` is 13·D + 10
   planes; the full set of 13·D + 12 needs `haralick,lbp,entropy,localStdDev`); quantisation over `rangeMin`/`rangeMax`, required after
   `pixel.colour_convert` or on any float input; the page's pointer.

Non-goals: a typed helper; an example script; NumPy-level agreement tests (the library's
reference and agreement tests cover the figures).
