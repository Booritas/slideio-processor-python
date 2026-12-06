# multiresolution_segmentation.py — user manual

`multiresolution_segmentation.py` runs slideio-processor's `segment.multiresolution`
operation over an image at several scales and shows the results side by side. It is the
operation's first demo: what to pass, what comes back, and what the scale does.

> **Data protection.** Slide paths and the slide id end up in logs and export files. Keep
> them in storage covered by your deployment's HIPAA Security Rule and GDPR controls, and
> choose a `--slide-id` that does not identify a patient.

---

## 1. Requirements

- The `slideio` wheel the package pins (2.11.1), then a `slideio-processor` wheel built with
  `segment.multiresolution` (library branch `feat/multiresolution-segmentation` or later).
- Pillow and NumPy, for the overlay picture.

## 2. Quick start

```
# A 256 x 256 tile at the default scales 20, 50 and 100
python examples/multiresolution_segmentation.py tile.png --out mrs

# A 2000 x 2000 region of a slide at three scales of your choice
python examples/multiresolution_segmentation.py slide.svs --out mrs \
    --roi 10000,8000,2000,2000 --scale 10,40,160
```

Open `mrs/scales.png` to compare the scales.

### 2.1 Only the tissue

When the workspace has a layer named `tissue`, every scale is restricted to its regions:
tiles outside the tissue are never read, and no region lies on the glass. Get the layer by
running `tissue_detection.py` into the same workspace first (by default `<out>/workspace`):

```
python examples/tissue_detection.py slide.svs --workspace mrs/workspace --out tissue
python examples/multiresolution_segmentation.py slide.svs --out mrs --level 2
```

The script says which case applies:

```
restricted to layer 'tissue' (3 regions)
no layer 'tissue' in the workspace: segmenting the whole scene
layer 'tissue' is empty: no tissue, so every scale finds no regions
```

An `--roi` and the tissue apply together: only tissue inside the ROI is segmented. To
segment the whole scene again, use another `--out` or `--workspace`.

## 3. What the operation does

Multiresolution segmentation (Baatz and Schäpe, 2000) splits an image into regions that are
each as homogeneous as the scale allows. "Multiresolution" is the literature's name: the
operation runs at one analysis level (`--level`), not across pyramid levels.

It starts from many small seeds (a lattice of cells snapped to the image's edges) and merges
neighbouring segments in rounds. A merge is allowed while the growth in heterogeneity it
causes stays below the square of the scale. Heterogeneity mixes two parts:

- **colour**: how much the merged segment's pixel values spread, weighted by its size;
- **shape**: how compact (close to a disc) and how smooth (close to its bounding box) the
  merged outline is.

`--colour-weight` (0 to 1, default 0.9) is colour's share against shape;
`--compactness-weight` (0 to 1, default 0.5) is compactness's share within shape.

**Seed scale.** The operation picks its seed spacing itself, from its memory ceiling, and
the script leaves it at that. The chosen value is not reported to Python yet.

## 4. Output

| File | Content |
|---|---|
| `regions_<scale>.geojson` | each scale's regions as polygons, level-0 pixel coordinates |
| `regions_<scale>.csv` | one row per region with its measurements (area, perimeter, ...) |
| `pipeline.json` | every stage of the workspace and the exports, to repeat the sweep with the CLI |
| `scales.png` | one panel per scale: its outlines over the image, captioned with the region count |
| `workspace/` | the workspace (`--workspace` puts it elsewhere) |

`<scale>` is the scale as written, with `.` turned into `_`: scale 12.5 writes
`regions_12_5.geojson`. The script prints a line per scale:

```
scale 20: 548 regions, mean area 120 px
scale 50: 124 regions, mean area 529 px
scale 100: 26 regions, mean area 2,521 px
```

To look at the regions on the image in slideio-view, open the image and use
File > Import Annotations... with one `regions_<scale>.geojson`.

## 5. Choosing a scale

Start with a wide sweep, for example `--scale 10,50,250`, and look at `scales.png`:

- regions cut through the structures you care about: the scale is too large;
- one structure is split into many regions: the scale is too small.

Then narrow the sweep around the panel that fits. The scale is not a size in pixels: the same
scale gives larger regions on flat areas and smaller ones on busy texture. Lower
`--colour-weight` if outlines come out ragged; raise `--compactness-weight` for rounder
regions.

`--minimum-region-px` is a check, not a filter: it states the finest region size, in
analysis-level pixels, you intend to resolve. No region can be finer than a seed, so the
library refuses the run when the value is below the seed scale, naming both values. It
removes and merges nothing.

## 6. Workspace and re-runs

Each scale is a stage `mrs_<scale>` writing layer `regions_<scale>`. Re-running with the
same `--out` reuses the workspace and re-runs the scales given. Stages from scales of an
earlier run stay in the workspace and in `pipeline.json`, but only the scales given are
exported and drawn. Their `regions_<scale>.geojson` and `.csv` files also stay in `--out`,
untouched, possibly from other settings: the script never deletes files. Use a new `--out`
(or `--workspace`) for a clean sweep.

An `--roi` that runs past the scene's edge is clipped to the scene, with a note on stderr;
one that misses the scene entirely exits with status 2.

## 7. Troubleshooting

The script stops at the first scale the library refuses, with `scale <scale>: <reason>` and
exit status 1. The most likely reason is a run too large for the operation's memory ceiling,
which is refused before any tile is read. Use an `--roi` or a coarser `--level`. A bad
option value exits with status 2 and names the option.

## 8. Option reference

| Option | Default | Meaning |
|---|---|---|
| `slide` | | slide or image file |
| `--driver` | from the extension | SlideIO driver |
| `--scene` | 0 | scene index |
| `--level` | 0 | analysis level |
| `--roi x,y,w,h` | the whole scene | region in level-0 pixels |
| `--scale` | 20,50,100 | comma-separated scales, run in this order |
| `--colour-weight` | 0.9 | colour against shape, 0 to 1 |
| `--compactness-weight` | 0.5 | compactness against smoothness, 0 to 1 |
| `--minimum-region-px` | 0 (no check) | finest region size intended, analysis-level pixels; refused below the seed scale |
| `--out` | required | output directory |
| `--workspace` | `<out>/workspace` | workspace directory |
| `--slide-id` | none | id written in the exports; not patient-identifying |
