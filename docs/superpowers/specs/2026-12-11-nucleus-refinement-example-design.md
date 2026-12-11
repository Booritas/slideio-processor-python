# Example: nucleus detection with object refinement — design

**Date:** 2026-12-11. **Size:** a moderate change to one example. **Branch:**
`feat/nucleus-refinement-example` from `main` (daa3b23, refine_objects bindings merged).
**Library design:** `extern/slideio-processor/docs/superpowers/specs/2026-12-10-object-refinement-design.md`
§3 (the spike's rules) and §7 (the stage as a caller declares it).

## 1. Intent

Show `segment.refine_objects` doing the job it was built for: after the watershed of
`examples/nucleus_segmentation.py`, revisit the nuclei and split clumps of touching nuclei
the watershed left as one object, and remove stained blobs that are not nuclei. The owner
picked approach 1: an option of the existing script, so the example runs the real H&E chain
on real slides.

- Goals: `--refine` adds a refinement stage; the script reports what it changed (removed,
  split, kept whole, oversize) and the overlay shows it; the defaults are the library spike's.
- Non-goals: refinement in fluorescence mode; merging fragments (no library support); tuning
  the rules per tissue type; changing the output of a run without `--refine`.
- Anti-goals: a refinement that cuts single nuclei (the neck test stays on by default); an
  option that changes file names a user's downstream tooling reads.

## 2. Approaches (the owner picked 1)

1. **`--refine` in `nucleus_segmentation.py` (picked).** Reuses the chain, the pixel-size
   handling, the tissue restriction and the exports. Longer script; the layer layout changes
   with the option.
2. **A new short `nucleus_refinement.py`** with threshold and connected components, then
   refinement. Clearer as a first look; duplicates detection and is not a real-slide tool.

## 3. Design

**Mode.** Brightfield only: the junk rule is a hematoxylin density. `--refine` in
fluorescence mode exits with a message (as the other brightfield-only options do).

**Layers and stages with `--refine`.**

```
tissue       semantic    stage tissue        (unchanged)
nuclei_raw   primitive   stage nuclei_raw    today's nuclei chain, measurements
                                             "Area,Perimeter,Shape,PlaneMean"
nuclei       semantic    stage nuclei        segment.refine_objects over nuclei_raw
```

Without `--refine` nothing changes: stage and layer `nuclei` are today's. Turning the option
on in an existing workspace redeclares stage `nuclei` (changed, so it re-runs); turning it off
redeclares it back; `nuclei_raw` stays in the workspace either way.

**The refinement stage** (r = nucleus radius in pixels, as `nuclei_parameters` computes it):

- Chain: `pixel.stain_deconvolution` → `pixel.gaussian_blur` (the raw chain's `BLUR_SIGMA`) →
  `segment.refine_objects(auxiliaryName="all", maximumObjectSizePx=ceil(6 r) (at most 4096),
  oversizeObjects="Keep", minimumAreaPx=<the raw stage's>, measurements="Area,Perimeter",
  actions=[junk, clumps])`; restricted to `nuclei_raw`; ROI as the raw stage.
- Bindings: `all` = `nuclei_raw` unfiltered; `junk` = `ObjectQuery(layer="nuclei_raw",
  at_most={<hematoxylin plane mean>: --junk-hematoxylin})`; `clumps` =
  `ObjectQuery(layer="nuclei_raw", at_least={"area": --clump-area-factor × median})`.
- Actions: `RefineAction("junk")` (remove); `RefineAction("clumps", operations=[
  ("pixel.distance_weight", {maximumDistancePx: ceil(r)}), ("segment.watershed",
  {minimumMarkerDistancePx: max(1, round(0.4 r)), maximumMarkerSpacingPx: ceil(6 r),
  unreachedForeground: "Drop"})], minimum_piece_area_px=round(0.3 × median),
  maximum_neck_ratio=--neck-ratio)`. Junk comes first: a pale clump is removed, not split.
- The median raw area is read from the workspace after the raw stage runs (NumPy median of
  `area` over `Workspace.batches`), so the refinement stage is declared after the raw stage
  has run. No raw nuclei: the refinement stage still runs and writes nothing.

**Options.** `--refine`; `--clump-area-factor` (default 1.8, > 1); `--junk-hematoxylin`
(default 0.40 optical density, ≥ 0; 0 turns the junk rule off by leaving its action out);
`--neck-ratio` (default 0.85, 0 to 1). The last three without `--refine` exit 2.

**Output.**

- Printed: the raw count, the refined count and the run's counts, e.g.
  `refinement: 302 raw -> 316 nuclei: 4 removed, 18 added by splits, 16 kept whole, 0 oversize`.
  The bindings cannot read derived-from edges, so "added by splits" is
  refined - (raw - removed): each split object adds its pieces minus one.
- Exports: `nuclei.geojson` / `nuclei.csv` are the refined nuclei (same names as today), plus
  `nuclei_raw.geojson` with `--refine`.
- Overlay (`--overlay`): raw outlines in red drawn first, refined outlines in green on top, so
  a removed object shows red only and a split one shows green cut lines inside red.
- `nuclei_pipeline.json` holds all three stages. The clump bound is this slide's median times
  the factor, a fixed number in the file: the manual says so.

**Tiles.** The refinement stage's halo is `maximumObjectSizePx` plus the action chain's halo;
`tile_size_px` is applied to the larger of the two stages' halos.

## 4. Risk to settle first (spike)

`PlaneMean` records `plane.<i>.mean` over the *segmenter's own input planes*. In this chain
the watershed's input is after `pixel.distance_transform`, so `plane.0.mean` may be the
distance, not the hematoxylin. The builder runs the raw stage on a real H&E region
(`JP2K-33003-1.svs` or a MoNuSeg crop) and finds which `plane.<i>.mean`, if any, carries the
blurred hematoxylin. **My call:** if one does, the junk rule bounds it; if none does, v1 ships
without the junk rule (`--junk-hematoxylin` not added), the clump rule alone, and the gap is
reported to the owner rather than worked around in the library.

## 5. Tests and manual

- `tests/test_example_nucleus_segmentation.py`: a synthetic RGB image with separate dark-purple
  discs, touching pairs, and pale-purple discs. `--refine` splits the pairs and removes the
  pale discs (if the junk rule ships); without `--refine` the outputs equal today's; `--refine`
  in fluorescence exits; the option checks exit 2; `nuclei_raw.geojson` and the three-stage
  pipeline file are written; a re-run without changes reports every stage up to date.
- `examples/nucleus_segmentation.md`: a "Refinement" section (what the rules are, the defaults
  and where they came from, reading the overlay, the fixed median in the pipeline file), the
  new options in the reference table.

## 6. Left to the builder

The synthetic test image; exact wording of the printed lines; how `nuclei_parameters`
exposes r.
