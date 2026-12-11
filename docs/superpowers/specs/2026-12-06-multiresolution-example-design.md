# Example: multiresolution segmentation scale sweep — design

Short design (a small change). Date 2026-12-06.

## Intent

The first demo of the library's new `segment.multiresolution` operation (Baatz & Schäpe
region merging; library branch `feat/multiresolution-segmentation`). A reader should come
away knowing how to call it and what its main parameter, `scale`, does: a larger scale gives
fewer, larger regions over the same pixels.

- Goal: one runnable script, `examples/multiresolution_segmentation.py`, in the style of
  `tissue_detection.py` (argparse, a workspace, exports slideio-view imports, a test file).
- Non-goals: tissue masking, nucleus work, a tuning guide, any binding change.
- Anti-goal: an example whose setup hides the operation. The operation call stays the
  visible centre of the script.

## Approaches (the user picked 2)

1. One run at one scale: simplest, but shows nothing about the parameter everyone tunes.
2. **Scale sweep** (picked): `--scale 20,50,100` declares one stage and one layer per
   scale in one workspace, exports each and draws the scales side by side.
3. Tissue detection first, then the operation inside the tissue: realistic, but half the
   script would be code the reader has seen in the other examples.

## Design

- **Input:** a slide path (any SlideIO-readable file, a PNG included), `--scene` (default 0),
  `--level` (analysis level, default 0), `--roi x,y,w,h` in level-0 pixels (default the whole
  scene). The PanNuke 256×256 tiles are the quick test input.
- **Parameters:** `--scale` (comma list of positive numbers, default `20,50,100`),
  `--colour-weight` (default 0.9) and `--compactness-weight` (default 0.5), passed to every
  stage; `--minimum-region-px` (default 0). Everything else stays at the operation's
  defaults, including the seed scale, which the operation derives from the memory ceiling.
  Bad values exit 2 with a message naming the option, as `--pixel-size-um` does.
- **Workspace:** `--workspace` (default `<out>/workspace`). One stage `mrs_<scale>` writing
  layer `regions_<scale>` per scale (the scale formatted with `:g`, `.` replaced by `_`).
  The stages are independent, run in the order given; re-running the script marks them
  stale so they recompute, as `tissue_detection.py` does.
- **Output, per scale:** `<out>/regions_<scale>.geojson` and `.csv`, and one
  `<out>/pipeline_<scale>.json` (the stage's `PipelineFile`, so the run can be repeated
  with the CLI). Printed per scale: the region count and the mean region area in pixels.
- **Overlay:** `<out>/scales.png`, the ROI read at the analysis level, one panel per scale
  with that scale's region outlines drawn on it, titled with the scale and count. Panels
  are scaled to at most 512 px wide.
- **Refusals:** a run the operation refuses (for example a level too large for its memory
  ceiling, or a scale that merges nothing) is reported with the library's message and the
  script exits 1; it does not catch and continue to the next scale.
- **Tests:** `tests/test_example_multiresolution.py`, on a synthetic image with a few flat
  coloured blocks plus noise: the sweep writes every file; region counts do not increase
  with scale; a bad `--scale` exits 2.
- **Manual:** a short section in the examples' docs, as `nucleus_segmentation.md` has.

## Sequencing

The operation exists only on the library branch. The example goes on the Python branch
`feat/multiresolution-example`, with the submodule `extern/slideio-processor` at
`feat/multiresolution-segmentation` (3d574c4); it merges after the library branch merges, and
the submodule is then re-pointed at library `main`.

## Left to the builder

The synthetic test image, the overlay's colours and layout, and the exact wording of the
printed lines.

Not possible today: printing the seed scale the operation chose. The resolved parameters
are reported only by the C++ `Pipeline::resolvedParameters`, which the bindings do not
expose; the library's follow-up to persist them on the stage record would make it available.
