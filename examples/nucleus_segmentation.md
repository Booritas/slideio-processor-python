# nucleus_segmentation.py — user manual

`nucleus_segmentation.py` finds cell nuclei in a whole-slide image with slideio-processor and
writes them as polygons and as a table of measurements. It handles both kinds of slide:

- **brightfield**: H&E, where nuclei are stained by hematoxylin;
- **fluorescence**: nuclei come from a nuclear stain channel such as DAPI or Hoechst.

It uses only the library's built-in operations. The chain runs tile by tile on all cores. A
nucleus that crosses a tile seam is still delivered whole, and the result is the same at
every tile size. The script sets the tile size from the chain's halo (see
[section 6.1](#61-derived-pixel-parameters)), so a wide `--max-nucleus-size-um` at a fine
pixel size stays within the library's memory ceiling.

> **Data protection.** Slide paths and the slide id end up in logs and export files. Keep
> them in storage covered by your deployment's HIPAA Security Rule and GDPR controls, and
> choose a `--slide-id` that does not identify a patient.

---

## 1. Requirements

- The `slideio` wheel the package pins (2.11.1), then the `slideio-processor` wheel; see the
  repository's README for how to install them.
- Pillow, only for `--overlay`.
- NumPy, which comes with `slideio`.

## 2. Quick start

Try a small region first. A full-resolution run over a whole 40x slide reads every pixel
once and takes minutes.

```
# H&E slide, a 1000 x 1000 region, with an overlay picture
python examples/nucleus_segmentation.py slide.svs --workspace ws --out out \
    --roi 2200,4500,1000,1000 --overlay

# Fluorescence slide; the DAPI/Hoechst channel is found by name
python examples/nucleus_segmentation.py fluorescence.qptiff --workspace ws --out out \
    --roi 6000,6000,1000,1000 --overlay

# The whole tissue of the slide (no --roi, so no overlay)
python examples/nucleus_segmentation.py slide.svs --workspace ws --out out
```

Open `out/nuclei_overlay.png` and check that the green outlines follow the nuclei. Then drop
`--roi` to process the whole slide.

## 3. What the script does

The script runs two **stages** in one **workspace** (four with `--seeds blob`, see
[section 6.4](#64-blob-seeding---seeds-blob); `--refine` adds one more).

| Stage | Level | What it does |
|---|---|---|
| `tissue` | the first level that is at least 32x downsampled | `segment.tissue_detect`. Brightfield uses saturation 0.07; fluorescence uses a triangle cut-off. Regions smaller than 0.05 mm² are dropped, or smaller than a quarter of the scene when that is less (a 256 px patch at 0.25 µm holds 0.004 mm²). When no region remains the script says `no tissue found` on stderr, and the nuclei stage, which reads only tiles inside the tissue, finds nothing. |
| `nuclei` | full resolution (level 0) | The chain below, run only on tiles inside the tissue regions |

The `nuclei` chain:

| # | Operation | Brightfield | Fluorescence | Purpose |
|---|---|---|---|---|
| 1 | `pixel.stain_deconvolution` | ✔ | — | Splits RGB into hematoxylin and eosin optical density (Ruifrok & Johnston) |
| 2 | `pixel.gaussian_blur` (σ = 1 by default, `--blur-sigma-px`) | ✔ | ✔ (the nuclear channel only) | Light smoothing |
| 3 | `pixel.threshold_*` | ✔ | ✔ | Marks nucleus pixels; see [section 5](#5-choosing-the-threshold) |
| 4 | `pixel.fill_holes` | ✔ | ✔ | Fills pale nuclear centres |
| 5 | `pixel.morph_open` (ellipse) | ✔ | ✔ | Removes specks, thin lines and spurs |
| 6 | `pixel.remove_large_objects` | ✔ (unless `--keep-large-areas`) | ✔ | Removes areas too large to be a nucleus (or a clump); see [section 6.2](#62-large-areas) |
| 7 | `pixel.distance_transform` | ✔ | ✔ | Gives a peak inside each nucleus and a dip where two touch |
| 8 | `segment.watershed` | ✔ | ✔ | One marker per peak, which splits touching nuclei at the dips. It measures area and perimeter. |

With `--seeds blob` three stages take the place of `nuclei`. Each starts with the smoothed
nuclear stain, steps 1 and 2 above:

| Stage | Operations after step 2 | Purpose |
|---|---|---|
| `nuclei_mask` | steps 3 to 6 above | The mask of the stained areas |
| | `segment.connected_components` | Writes each area as an object, touching nuclei together |
| `nuclei_seeds` | `pixel.blob_response` | The scale-normalised Laplacian of Gaussian, largest at a nucleus's centre at the scale matching its size |
| | `segment.local_maxima` | One seed per maximum above `--seed-floor`; of two within the seed distance only the stronger is kept |
| `nuclei` | `pixel.math` | The smoothed stain inside the mask, 0 outside. The watershed takes 0 as background, so a pixel whose stain is exactly 0, such as a white centre filled in the mask, stays out of the nucleus. |
| | `segment.watershed` | Floods the masked stain from the seeds. A mask area no seed reaches is dropped and counted. It measures area and perimeter. |

### 3.1 Mode

`--mode` picks `brightfield` or `fluorescence`. Without it, a 3-channel scene counts as
brightfield and any other channel count as fluorescence. A 3-channel fluorescence slide
therefore needs `--mode fluorescence`. Brightfield mode refuses a scene that does not have 3
channels.

In fluorescence mode the nuclei come from one channel:

- `--nuclear-channel` names it, as an index (`0`) or a channel name (`DAPI`, case-insensitive).
- Without it, the script uses the single channel whose name contains "DAPI" or "Hoechst".
  If there is no such channel, or more than one, it stops and lists the channels.

### 3.2 Pixel size

All size options are in micrometres, and the script converts them to pixels using the
level-0 pixel size:

1. `--pixel-size-um`, when given;
2. otherwise the size the slide reports, if that is above 0 and at most 20 µm;
3. otherwise 0.25 µm, with a warning on stderr.

The 20 µm limit exists because plain TIFF files often carry a 72 or 96 dpi default. That
reads as 353 or 265 µm per pixel, which would turn every nucleus into a fraction of a pixel
and find nothing. If the warning appears, pass the real value (for example
`--pixel-size-um 0.25` for a 40x scan, or about 0.5 for 20x).

The script prints the size it uses, as `pixel size: <v> um (from the slide)` or
`(override)`. When that size differs from what the slide reports, the script gives it to
the workspace as its pixel size, so the micrometre values of `nuclei.csv`, the GeoJSON
and the TIFF tags are the same as on the console. A reused workspace that holds an
earlier override drops it when the slide's own size is in use.

## 4. Output

Everything goes to `--out`, which is created if it is missing.

| File | Contents |
|---|---|
| `nuclei.geojson` | One polygon per nucleus in level-0 pixel coordinates. QuPath and slideio-view can import it. |
| `nuclei.csv` | One row per nucleus with area and perimeter, plus micrometre values, from the pixel size printed on the console |
| `nuclei_raw.geojson` | With `--refine`: the raw nuclei before refinement (see [section 6.3](#63-refinement---refine)) |
| `nuclei_pipeline.json` | The stages of this run (two; four with `--seeds blob`; one more with `--refine`) and the exports as a pipeline file, to run on other slides (see [section 8](#8-reusing-the-settings-on-other-slides)) |
| `nuclei_overlay.png` | Written with `--overlay` (which needs `--roi`). Green outlines over the region, scaled to at most 2000 px wide. Fluorescence shows the nuclear channel in grey, stretched to its 99.5th percentile. With `--refine`, the raw nuclei are drawn first in red. |

Console output looks like this (the numbers are illustrative):

```
mode: brightfield
threshold: multi-otsu, 3 classes, cut 2
tile: 1024 px (chain halo 235 px)
stage tissue: 3 objects written
stage nuclei: 380 objects written
380 nuclei
area: mean 31.2 um^2, min 5.1, max 140.6
density: 6,080 nuclei per mm^2 of the region
wrote out/nuclei.geojson, nuclei.csv, nuclei_pipeline.json
wrote out/nuclei_overlay.png
```

Progress (`nuclei: 42.0% (120/286 tiles)`) goes to stderr. The density line appears only
with `--roi`.

## 5. Choosing the threshold

The threshold decides which pixels are nucleus. It matters more than any other setting.
`--threshold-method` picks one of five methods:

| Method | Cut-off | Options |
|---|---|---|
| `fixed` | One given value for the whole slide | `--threshold-value`, or `--hematoxylin-threshold` (brightfield, optical density) / `--nuclear-threshold` (fluorescence, pixel units) |
| `otsu` | Otsu's cut-off over the slide's histogram, two classes | — |
| `multi-otsu` | Otsu with several classes, cut at one class boundary | `--threshold-classes` (2–5, default 3), `--threshold-cut` (1 to classes−1, default the top boundary) |
| `percentile` | The value below which the given share of pixels lies | `--threshold-percentile` (0–100, default 75) |
| `adaptive` | Each pixel against the mean of the window around it | `--threshold-offset` (fluorescence also accepts `--nuclear-offset`) |

**Defaults:** `multi-otsu` in brightfield, `adaptive` in fluorescence. Giving a value
(`--threshold-value`, `--hematoxylin-threshold` or `--nuclear-threshold`) selects `fixed` by
itself.

### 5.1 Details per method

- **fixed**
  - In brightfield the value is the hematoxylin optical density of a nucleus pixel. Without
    a value it is 0.3.
  - In fluorescence it is in the channel's pixel units, and a value is required.
- **otsu, multi-otsu, percentile** (the histogram methods)
  - They count the blurred values over the whole region processed, in 1024 bins over a
    fixed range: 0–4 optical density for hematoxylin, or 0 to the channel type's maximum in
    fluorescence (255 for 8-bit, 65535 for 16-bit).
  - Fluorescence channels of other types (float, 32-bit) have no known range. Use `fixed` or
    `adaptive` for them.
- **multi-otsu**
  - With 3 classes the histogram splits into background, stroma or cytoplasm, and nuclei.
  - The default cut (the top one, 2) keeps the darkest class, so stroma stays apart from
    nuclei.
  - `--threshold-cut 1` would keep stroma too.
- **percentile**
  - `--threshold-percentile 75` keeps the top 25 % of pixels.
  - It assumes the nuclei cover about that share of the region.
- **adaptive**
  - A pixel counts as nucleus when it is brighter (fluorescence) or denser (brightfield)
    than the mean of its window by the offset.
  - Window: the largest nucleus in fluorescence, twice that in brightfield, at most 1025 px.
  - Default offset: 0.2 optical density in brightfield. In fluorescence it is 2 % of the
    channel type's range: 5 for 8-bit, 1311 for 16-bit.
  - A local cut-off keeps packed nuclei apart: where cells crowd, the space between nuclei is
    often brighter than the nuclei of sparse tissue.
  - `--threshold-offset` is described in [section 5.2](#52-the-adaptive-offset).

### 5.2 The adaptive offset

`--threshold-offset` is the margin by which a pixel must stand out from its own
neighbourhood to count as nucleus. It applies to `--threshold-method adaptive` only; with any
other method it is refused.

For every pixel the operation `pixel.threshold_adaptive` takes the mean of a square window
centred on it and keeps the pixel when

```
pixel value > window mean + offset
```

(The library's own parameter is subtracted from the mean, so the script passes it negated;
`nuclei_pipeline.json` therefore shows `offset: -0.2` for the brightfield default.)

- A **larger offset** demands that a nucleus be more clearly denser (brightfield) or brighter
  (fluorescence) than its surroundings, so fewer pixels pass. Raise it when stroma, background
  texture or autofluorescence is picked up as nuclei.
- A **smaller offset** is more permissive. Lower it when faint nuclei are missed. Zero keeps
  anything above its local mean; a negative value admits pixels below it, which is rarely
  useful.
- The comparison is local, so the offset does not have to follow the overall staining
  intensity of the slide the way a fixed value does. That is why `adaptive` is the
  fluorescence default.

The offset is in the units of the plane being thresholded:

| Mode | Plane | Unit | Default |
|---|---|---|---|
| brightfield | hematoxylin after deconvolution and blur | optical density | 0.2 |
| fluorescence | the nuclear channel after blur | the scene's pixel units | 2 % of the type's range: 5 for 8-bit, 1311 for 16-bit |

In fluorescence `--nuclear-offset` is the same option under a mode-specific name; giving both
is refused, and `--nuclear-offset` is refused in brightfield. A fluorescence channel that is
neither 8-bit nor 16-bit has no default, so pass an offset or a fixed value.

The window is not a separate option. It follows from `--max-nucleus-size-um` and the pixel
size (see [section 6.1](#61-derived-pixel-parameters)): about one largest nucleus wide in
fluorescence, twice that in brightfield, made odd and capped at 1025 px. With the defaults at
0.25 µm that is 61 px in fluorescence and 121 px in brightfield. A window about the size of
a nucleus makes the local mean a mix of nucleus and surroundings, which is what keeps packed
nuclei apart: where cells crowd, the mean is high and the cut-off rises with it.

### 5.3 Which method to use (brightfield)

No single fixed hematoxylin value fits every slide. On the 14 MoNuSeg images (1000 × 1000
crops, 0.25 µm pixels), the best fixed value ranges from 0.4 to 1.0. Estimating the cut-off
from the slide's own histogram does better:

| Method | Mean F1 (14 images) | TCGA-AO-A0J2 (stroma-heavy) |
|---|---|---|
| Best fixed value, chosen per image | 0.844 | 0.80 |
| `percentile` 75 | 0.829 | 0.78 |
| `otsu` (2 classes) | 0.809 | 0.64 |
| `multi-otsu`, 3 classes, top cut (default) | 0.802 | 0.79 |
| One fixed value (1.0) for all | 0.455 | 0.80 |
| One fixed value (0.3) for all | ≈ 0.1 | — |

The methods fail in different places:

- **2-class Otsu** cuts between background and stroma where the stroma holds much stain, so
  the stroma becomes "nucleus".
- **3-class Otsu** over-shoots on images with little stroma and loses faint nuclei.
- **Percentile** assumes a nuclear fraction.

Check the choice on an overlay of a few regions per staining batch.

### 5.4 Invalid combinations

The script stops with a message, rather than ignoring an option, when:

- an option belongs to another method, for example `--threshold-classes` with `percentile`,
  or `--threshold-offset` with `otsu`;
- an option belongs to the other mode: `--hematoxylin-threshold` in fluorescence, or
  `--nuclear-threshold`, `--nuclear-offset` or `--nuclear-channel` in brightfield;
- two spellings of the same setting are both given, for example `--threshold-value` and
  `--hematoxylin-threshold`;
- a value is out of range: classes outside 2–5, a cut outside 1 to classes−1, or a
  percentile outside 0–100.

## 6. Size options

Three sizes in micrometres set every pixel parameter of the chain:

| Option | Default | Effect |
|---|---|---|
| `--nucleus-diameter-um` | 3 | Diameter of the smaller nuclei to find. It sets the opening (narrower objects are removed), the hole size filled, and, unless `--marker-distance-um` is given, how close two watershed seeds may be. With `--seeds blob` give the typical diameter instead: it also sets the blob scales ([section 6.4](#64-blob-seeding---seeds-blob)). |
| `--max-nucleus-size-um` | 15 | Largest width or height of a nucleus. It sets the large-area removal, the watershed marker spacing and the adaptive window. |
| `--min-area-um2` | 5 | Nuclei smaller than this are dropped. |

### 6.1 Derived pixel parameters

With r = max(2, diameter / pixel / 2) and L = max(2r, max-size / pixel):

| Parameter | Formula | At 0.25 µm, defaults |
|---|---|---|
| Hole size filled | ⌈2r⌉ | 12 px |
| Marker distance | max(1, ⌊0.6 r⌋), or max(1, ⌊`--marker-distance-um` / pixel⌋) ([section 6.5](#65-declumping---blur-sigma-px---marker-distance-um)) | 3 px |
| Minimum marker value | 0.3 r | 1.8 |
| Opening radius (element 2k+1) | max(⌈0.3 r⌉, marker distance + 1) | 4 (9 × 9 px) |
| Distance cap | ⌈L/2⌉ + 1 | 31 px |
| Marker spacing, large-area limit | L in brightfield, 3L in fluorescence | 60 px / 180 px |
| Adaptive window | ⌈L⌉, doubled in brightfield, odd, ≤ 1025 | 121 px / 61 px |
| Minimum area | min-area / pixel² | 80 px |
| Chain halo, with distance seeding (for `--seeds blob` see [section 6.4](#64-blob-seeding---seeds-blob)) | The sum of the operations' halos: blur ⌈3 × `--blur-sigma-px`⌉, hole size, 2 × opening radius, large-area limit, distance cap, 2 × marker spacing + 1, and half the adaptive window with `adaptive` | 235 px |
| Tile, with distance seeding | max(256, min(1024, 2048 − 2 × halo)) | 1024 px |

The library grows every tile by the chain's halo and keeps one grown tile's buffers and
working set, dominated by `segment.watershed`, within its memory ceiling (2 GiB by default).
The marker spacing drives the halo, so a large `--max-nucleus-size-um` at a fine pixel size
makes it wide: with distance seeding, 55 µm at 0.25 µm gives 795 px, and a 1000 px tile grown to 2590 px would
need more than the ceiling. The tile is therefore sized so the grown side stays within
2048 px, which fits with room to spare. A halo above about 1100 px leaves the 256 px minimum
tile too large for the ceiling, and the library refuses the run with a message naming the
sizes; lower `--max-nucleus-size-um` then. With `--seeds blob` the same limits apply to the
widest of its three halos ([section 6.4](#64-blob-seeding---seeds-blob)). In fluorescence that
one reaches the ceiling at a smaller `--max-nucleus-size-um`: 25 µm at 0.25 µm gives 1204 px,
against 1025 px with distance seeding.

### 6.2 Large areas

With distance seeding, `segment.watershed` fails the whole run when part of the foreground is
not reachable from any marker within the marker spacing, since a tile could not decide it.
(With `--seeds blob` it drops and counts that part instead; see
[section 6.4](#64-blob-seeding---seeds-blob).) The chain is built so that this does not happen:

- the opening removes whatever would get no marker;
- `pixel.remove_large_objects` removes every connected area wider or taller than the spacing.

The spacing differs by mode:

- **Brightfield**
  - The spacing is `--max-nucleus-size-um`. Any stained area wider than one nucleus is
    removed whole: a fold, a keratin band, a dark artefact, but also a clump of touching
    nuclei. Any nucleus touching such an area goes with it.
  - If the threshold is far too low, nuclei merge into large areas and *disappear* instead
    of failing the run. A sudden drop in the count is the sign.
  - `--keep-large-areas` leaves the step out. Such an area then fails the run instead,
    except with `--seeds blob` ([section 6.4](#64-blob-seeding---seeds-blob)).
    (`--remove-large-areas` is the default, spelled out.)
- **Fluorescence**
  - Packed nuclei often touch, so the spacing is 3 × `--max-nucleus-size-um`. A clump up to
    that wide is split at its peaks, and only a larger bright area (a fold, a long strand)
    is removed.
  - A smaller non-nucleus object, such as a short strand along the tissue edge, is kept and
    segmented as an object.
  - The two large-area options are refused in this mode.

### 6.3 Refinement (`--refine`)

The watershed splits touching nuclei at the dips of the distance transform. Two nuclei that
overlap so much that their union has a single peak stay one object, about twice the size of
a nucleus. `--refine` (brightfield only) adds a stage (the third, or the fifth with
`--seeds blob`) that looks at such objects again with `segment.refine_objects`:

```
python examples/nucleus_segmentation.py slide.svs --workspace ws --out out --refine
```

- The watershed writes `nuclei_raw` instead of `nuclei`, a primitive layer, so every refined
  nucleus records the raw object it came from.
- After it runs, the script takes the median area of the raw nuclei. A raw nucleus of at
  least `--clump-area-factor` (default 1.8) times that median is a **clump**.
- In a clump, the blurred hematoxylin is weighted by the distance to the clump's edge
  (`pixel.distance_weight`, up to one nucleus radius) and flooded again from one marker per
  peak (`segment.watershed`, markers at least 0.4 radius apart). Pieces smaller than 0.3 of
  the median area, or than `--min-area-um2`, are merged back.
- The split is kept only where the clump is narrow at the cut: the cut is at most
  `--neck-ratio` (default 0.85) times as wide as the narrower piece. Otherwise the clump is
  kept whole. `--neck-ratio 1` accepts every split.
- Every other raw nucleus passes through unchanged. A nucleus is written once, with the area
  and perimeter of the result.

The console reports the counts. On a 1000 × 1000 px H&E crop (MoNuSeg, 0.25 µm per pixel):

```
stage nuclei_raw: 523 objects written
stage nuclei: 562 objects written
refinement: 523 raw -> 562 nuclei: 0 removed, 39 added by splits, 29 kept whole, 0 oversize
```

With `--neck-ratio 1` the same crop gives `81 added by splits, 3 kept whole`. The neck test
decides how many clumps are cut; a higher value also cuts a single elongated nucleus, so
check an overlay before raising it.

**Merging fragments.** The watershed can also cut one nucleus into pieces.
`--merge-distance-um` glues such pieces back together; without it nothing is merged.

```
python examples/nucleus_segmentation.py slide.svs --workspace ws --out out --refine --merge-distance-um 1
```

- A raw nucleus of at most `--fragment-area-factor` (default 0.5) times the median area is a
  **fragment**. Only fragments merge, never normal-sized neighbours. The factor must be below
  `--clump-area-factor`. Equal halves of a nucleus need a factor of 0.6 or more.
- Two fragments merge when they lie at most `--merge-distance-um` apart, edge to edge. The
  distance is counted in horizontal and vertical pixel steps, so a diagonal gap counts as
  longer than it looks. It is rounded to whole pixels, at least one, and capped at the
  largest object the stage refines.
- Across a gap, the script also tests the blurred hematoxylin on the straight path between
  the two fragments. Its lowest value must be at least `--merge-bridge-fraction` (default 0.5)
  of the hematoxylin in the fragment pixels beside the path; 0 merges on distance alone.
- **Touching fragments always merge**, whatever the bridge fraction, because there is no path
  between them to test. Only a lower `--fragment-area-factor` keeps two small touching nuclei
  apart.
- A third nucleus on the path keeps two fragments apart. Merging is transitive: a chain of
  fragments becomes one nucleus.
- The fragments action runs no further segmentation, so a merged group is kept whole.

The summary line then has one more figure, `<m> merged away`, after `removed`: the raw
nuclei that disappeared into merged ones, the members of each group less one.

`added by splits` is `refined - (raw - removed - merged)`, where `merged` is 0 without
`--merge-distance-um`. `kept whole` counts clumps the neck test refused. `oversize` counts
raw nuclei wider or taller than the largest object the stage refines (six nucleus radii, and
at least `--max-nucleus-size-um`); they pass through unrefined. A merged group that large
also stays as it was, and each of its members is counted. In brightfield with the default
`--remove-large-areas` no raw nucleus is that large, so without merging it stays 0; a long
chain of merged fragments can reach it.

Check the effect with `--overlay`: the raw nuclei are drawn first in red, the refined ones
over them in green. Where the two agree only green shows; a red outline left visible marks a
raw nucleus that refinement changed, and green lines across a former clump are its cuts.

Notes:

- The clump bound is a number in the stage, from this slide's median. A re-run with the same
  raw nuclei keeps the refinement (`refinement: 523 raw -> 562 nuclei (up to date)`); a
  change that alters the raw nuclei changes the median and runs it again.
- The refinement stage holds a whole clump and its surroundings in memory, so with
  `--refine` the tile may be smaller than without (the script prints both halos).
- Without `--refine`, `--clump-area-factor`, `--neck-ratio`, `--merge-distance-um`,
  `--merge-bridge-fraction` and `--fragment-area-factor` are refused, and the output is the
  same as before. The last two also need `--merge-distance-um`. Running without `--refine` in
  a workspace refined earlier replaces the stages again; the `nuclei_raw` stage stays in the workspace but is left out of
  `nuclei_pipeline.json`, and an earlier `nuclei_raw.geojson` in `--out` is not removed.
- The refinement selects clumps by area only. A selection by stain intensity (to remove
  pale non-nuclei) would need the hematoxylin mean per raw nucleus, which the watershed
  does not record: its own input is the distance transform, or with `--seeds blob` the masked
  stain, of which the script records no mean.

### 6.4 Blob seeding (`--seeds blob`)

By default the watershed takes its seeds from the shape of the mask: one per peak of the
distance transform. Two nuclei whose union has no neck give one peak and stay one object.
`--seeds blob` takes the seeds from the intensity of the stain instead, in both modes:

```
python examples/nucleus_segmentation.py slide.svs --workspace ws --out out \
    --seeds blob --nucleus-diameter-um 5
```

**When to use it.** Use it for packed, touching nuclei that are each densest near the centre,
so that the staining dips between them. On a synthetic slide, one convex stained area of
radius 16 px with two intensity centres 14 px apart is one object with distance seeding. With
blob seeding it is two halves of 374 and 345 px.

**When not to.** Flat clumps, without a dip between the nuclei, gain nothing. Blob seeding can
also do worse: with centres 10 px apart and only a shallow dip, it left a pair as one object
that distance seeding split at the neck of the mask. Compare both on an overlay of the same
region.

Three stages replace the single `nuclei` stage:

- `nuclei_mask` writes the stained areas, touching nuclei together. They are the areas the
  distance transform would have received.
- `nuclei_seeds` writes one pixel per seed.
- `nuclei` floods the stain inside the mask from the seeds. Where each of two touching nuclei
  has its own seed, the cut follows the intensity valley between them. A pixel whose stain is
  exactly 0, such as a white centre filled in the mask, stays out of the nucleus.

[Section 3](#3-what-the-script-does) lists their operations. The sizes follow from the same
options, with r as in [section 6.1](#61-derived-pixel-parameters):

| Parameter | Formula | At 0.25 µm, defaults |
|---|---|---|
| Smallest blob scale (σ) | 0.42 r | 2.52 px |
| Largest blob scale (σ) | 0.7 r, which is 0.35 × the diameter | 4.2 px |
| Number of scales | 3 | 3 |
| Seed distance | the marker distance, as in section 6.1 | 3 px |
| Seed floor | `--seed-floor` | 0 |
| Marker spacing, minimum area | as in section 6.1 | 60 px / 180 px, 80 px |

**Set `--nucleus-diameter-um` to the typical nucleus.** With distance seeding it is the
diameter of the smaller nuclei; here it also sets the blob scales, and the default of 3 µm is
small for many tissues. A nucleus well above the given diameter can be cut into several. On a
synthetic slide of 16 flat discs 8 µm wide:

| `--nucleus-diameter-um` | Nuclei found (16 is right) |
|---|---|
| 3 | 48 |
| 4 to 8 | 16 |

A larger diameter has a cost: the opening grows with it and removes small nuclei. At 5 µm and
0.25 µm per pixel it removes objects narrower than 15 px (3.75 µm).

**`--seed-floor`** is the blob response a seed must exceed. It suppresses seeds on weak texture
and is in the units of the plane:

| Mode | Unit | Default |
|---|---|---|
| brightfield | hematoxylin optical density | 0 |
| fluorescence | the scene's pixel units | 0 |

Start at 0. If texture inside the nuclei gives extra seeds, raise the floor in small steps
until they are gone, and stop before the script reports many more dropped pixels. The floor
does not repair large nuclei cut into pieces. On the discs above at 3 µm, floors from 0.05 to
0.2 kept all 48 pieces and 0.3 removed every nucleus. Raise the diameter for those.

The console reports the seeds and what they did not reach. This is the synthetic slide of
touching pairs, 16 nuclei in 12 stained areas, with `--nucleus-diameter-um 5` and a floor of 0:

```
stage nuclei_mask: 12 objects written
stage nuclei_seeds: 20 objects written
stage nuclei: 16 objects written
```

With `--seed-floor 0.3`, too high for this slide, the pairs lose their seeds:

```
stage nuclei_seeds: 8 objects written
stage nuclei: 8 objects written, 2876 pixels dropped
```

- The `objects written` of `nuclei_seeds` is the number of seeds. It includes seeds in tissue
  outside the mask, which make no nucleus, and seeds whose piece is smaller than
  `--min-area-um2`, which is left out. It can therefore exceed the number of nuclei.
- `pixels dropped` counts mask pixels that no seed reaches. They are left out of the result.
  Pieces below `--min-area-um2` are not in this count, nor are touching groups left out whole
  at the edge of `--roi` or of the tissue (see the notes below). The text is absent when
  nothing was dropped.

Notes:

- `--refine` (brightfield only) may follow. The blob-seeded watershed then writes
  `nuclei_raw`, and the refinement runs on it as in [section 6.3](#63-refinement---refine).
- The tile line names the halo of each stage, and the widest one sets the tile. With
  `--max-nucleus-size-um 35` at 0.25 µm:

  ```
  tile: 920 px (halos: nuclei_mask 163, nuclei_seeds 19, nuclei 564 px)
  ```

  | Stage | Halo (the blur's is ⌈3 × `--blur-sigma-px`⌉, 3 by default) |
  |---|---|
  | `nuclei_mask` | blur, hole size, 2 × opening radius, large-area limit, and half the adaptive window with `adaptive` |
  | `nuclei_seeds` | blur, ⌈3 × largest blob scale⌉, seed distance |
  | `nuclei` | blur, 4 × marker spacing + 1 |

  The watershed's own halo is 4 × the marker spacing here, against 2 × with distance seeding,
  because it drops the pixels no seed reaches instead of failing the run. A large
  `--max-nucleus-size-um` therefore shrinks the tile sooner, except with
  `--threshold-method adaptive` in brightfield, where the halo of distance seeding is wider
  (with the default large-area removal).
- With `--seeds blob`, `--keep-large-areas` does not fail the run. The part of a large area
  within the marker spacing of a seed is written as objects, and the rest is counted in
  `pixels dropped`. A fold can therefore come out as nuclei.
- At the edge of `--roi`, and of the tissue, blob seeding can lose nuclei that distance seeding
  keeps. A nucleus whose seed lies outside is dropped, or joined to a touching nucleus whose
  seed lies inside. A touching group whose topmost pixel lies outside is left out whole,
  without being counted. Judge the result away from the edge, or give a region wider on every
  side than the one of interest by `--max-nucleus-size-um` (3 times that in fluorescence).
- Without `--seeds blob`, `--seed-floor` is refused, and a negative floor always is.

### 6.5 Declumping (`--blur-sigma-px`, `--marker-distance-um`)

Two options decide how many seeds a clump of touching nuclei gets, and so how many objects it
becomes. Both work in either mode and with either `--seeds`:

```
python examples/nucleus_segmentation.py slide.svs --workspace ws --out out \
    --roi 2200,4500,1000,1000 --overlay --blur-sigma-px 2
```

**`--blur-sigma-px`** (default 1) is the sigma of the smoothing before the threshold and the
watershed, in pixels. More smoothing removes small peaks, so a clump usually gets fewer seeds. Not
always: on eight two-lobed nuclei with blob seeding, sigma 3 and 4 raised the count from 8 to
16. More smoothing also rounds off the necks between touching nuclei, so real pairs can merge.
It moves the outlines too: on the first slide below, a pair's area falls from 719 px at sigma 1
to 615 px at sigma 3. Small or pale-rimmed nuclei can shrink until the opening removes them: of
eight nuclei 13 px wide with a small dark centre and a pale rim, sigma 1 found all and sigma 2
none. The blur also moves an estimated cut-off, since the histogram methods count the blurred
values ([section 5.1](#51-details-per-method)); every figure here uses a fixed threshold of 0.3,
and the default threshold was not measured. The option reaches the `nuclei_mask`,
`nuclei_seeds` and `nuclei` stages (`nuclei_raw` with `--refine`). It does not reach the
refinement stage, whose blur stays at 1.

**`--marker-distance-um`** (default 0.6 r, with r as in
[section 6.1](#61-derived-pixel-parameters)) is the distance at or below which two peaks are
one nucleus. A larger distance gives fewer objects, a smaller one more. In pixels, d, it is rounded
down, with a minimum of 1: 0.6 µm at 0.25 µm per pixel is 2 px. It also sets two other things:

- The opening radius, max(⌈0.3 r⌉, d + 1). A wider distance therefore removes narrow nuclei:
  where d + 1 is the larger term, those less than 2 (d + 1) + 1 pixels wide. With `--seeds blob`
  the opening acts on the mask in the same way.
- With `--seeds blob`, the distance within which `segment.local_maxima` keeps only the stronger
  of two seeds, and with it the halo of the `nuclei_seeds` stage.

**Measured.** These are synthetic, noise-free slides; no real slide was measured. They are
all brightfield, at 0.25 µm per pixel with `--hematoxylin-threshold 0.3`; no fluorescence slide
was run. The tables give the number of objects. No run in them dropped a pixel.

Slide 1 has 8 separate nuclei and 4 touching pairs without a neck, 16 nuclei in all
(`--nucleus-diameter-um 5`, r = 10 px, default distance 6 px):

| `--seeds` | Blur sigma | 1 µm (4 px) | 1.5 µm (6 px, default) | 2 µm (8 px) | 2.5 µm (10 px) |
|---|---|---|---|---|---|
| `distance` | 0.5 | 12 | 12 | 12 | 12 |
| `distance` | 1, 2 or 3 | 12 | 12 | 12 | 4 |
| `blob` | 0.5 | 16 | 16 | 16 | 16 |
| `blob` | 1 or 2 | 16 | 16 | 16 | 8 |
| `blob` | 3 | 16 | 16 | 16 | 4 |

- With distance seeding no setting splits a pair, since its outline has no dip.
- At 10 px the opening is 23 px wide. From sigma 1 it removes the 8 separate nuclei, which are
  21 px wide at sigma 1. The lower count is lost nuclei, not a better split. At sigma 0.5 the
  outlines are a little wider, and the nuclei stay.
- With blob seeding, sigma 3 and 10 px together also merge each pair.

Slide 2 has 8 separate discs and 4 lines of three overlapping discs, 20 discs in all, each 6 µm
(24 px) wide. The table is for `--nucleus-diameter-um 9`, too large for them (r = 18 px, default
distance 10 px). At the right diameter, 6, distance seeding finds all 20 with no other option;
blob seeding still finds 12:

| `--seeds` | Blur sigma | 1.8 µm (7 px) | 2.7 µm (10 px, default) | 3.6 µm (14 px) | 4.5 µm (18 px) |
|---|---|---|---|---|---|
| `distance` | 0.5 or 1 | 20 | 12 | 0 | 0 |
| `distance` | 2 or 3 | 12 | 12 | 0 | 0 |
| `blob` | 0.5, 1, 2 or 3 | 12 | 12 | 0 | 0 |

- With distance seeding and the smaller distance, the lines are split into their discs. A sigma
  of 2 smooths the necks away and merges them again.
- From 14 px the opening is at least 31 px wide and removes everything. These distances are
  scaled from the 9 µm, so the zeros too come from the wrong diameter.

Slide 3 has 16 separate flat discs 8 µm wide. With `--seeds blob` and the default diameter of
3 µm, too small for them, each is cut into three:

| `--seeds blob` with | Objects (16 is right) |
|---|---|
| the defaults (sigma 1, distance 3 px) | 48 |
| `--blur-sigma-px 2` | 16 |
| `--marker-distance-um 1.5` (6 px) | 16 |

**How to choose.** Compare settings on an overlay of the same region.

1. Start with the defaults, and with `--nucleus-diameter-um` right for the tissue.
2. If one nucleus is cut in two, raise the blur one step, for example from 1 to 2. More
   blur can shrink small or pale-rimmed nuclei until the opening removes them.
3. If one nucleus still gives two objects, raise the distance a little. This also widens the
   opening, so nuclei narrower than about twice the distance are removed. After each change,
   check on the overlay that no nucleus has disappeared, and go back if one has. The count alone
   does not tell: joining a cut nucleus lowers it too.
4. If touching nuclei stay one object although the mask has a neck between them, check
   `--nucleus-diameter-um` first, then lower the distance. On slide 2 at the given 9 µm, with
   distance seeding, 1.8 µm instead of 2.7 restores the 20 discs that the right diameter gives
   by default.
5. A touching pair without a neck in its outline is not a case for these options. Use
   `--seeds blob` ([section 6.4](#64-blob-seeding---seeds-blob)) when the stain dips between
   them, or `--refine` ([section 6.3](#63-refinement---refine)).

Steps 2 and 3 worked for blob seeding on slide 3, and step 4 for distance seeding on slide 2.
Steps 2 and 3 did not work for distance seeding on eight two-lobed nuclei, each two discs 24 px
wide with centres 16 px apart (`--nucleus-diameter-um 5`): sigma 2 to 4 left every one cut in
two, and only sigma 6 joined them. No distance joined them: there were 16 objects up to 2.5 µm
and none at 3 µm, where the opening had removed them all.

The tables above go no lower than 0.4 r; separate runs down to 1 px split no single nucleus on
slides 1 to 3 with distance seeding.

**Limits.** Both options must be greater than 0. The script sets no upper limit, but the library
refuses extreme values and names its own parameters, not the options:

- A blur whose kernel would exceed 1025 px (a sigma above about 170) fails with a message from
  `pixel.gaussian_blur` naming `sigma`.
- A distance above the marker spacing ([section 6.1](#61-derived-pixel-parameters)) fails with
  a message from `segment.watershed` naming `minimumMarkerDistancePx`.

## 7. Workspace and re-runs

`--workspace` is created when it is missing and reused when it exists. Each stage is
compared with the one stored there:

- unchanged parameters keep the earlier result (`stage tissue: up to date`);
- changed parameters replace the stage and mark it, and the stages after it, stale. They run
  again.

So when you tune the threshold, only `nuclei` runs again; the tissue detection is kept. Use
a separate workspace for each slide (and scene).

With `--seeds blob`, a new threshold runs `nuclei_mask` and `nuclei` again and keeps the seeds.
A new `--seed-floor` runs `nuclei_seeds` and `nuclei` again and keeps the mask.

One workspace can switch between `--seeds distance` and `--seeds blob`. The switch replaces the
`nuclei` stage and its result. The `nuclei_mask` and `nuclei_seeds` stages stay in the
workspace after a switch to `distance`, and a switch back reuses them when their parameters are
unchanged.

## 8. Reusing the settings on other slides

`nuclei_pipeline.json` holds the stages of the last run and the exports. Run it on another slide without
this script:

```
slideio-processor run --pipeline out/nuclei_pipeline.json --slide other.svs ...
```

The pixel parameters in it were computed for the first slide's pixel size. Regenerate the
file for slides scanned at a different resolution.

The pixel size is not in the pipeline file; it lives in the workspace. If the script printed
`pixel size: <v> um (override)`, pass the same value with `--pixel-size-um <v>`. Otherwise
the micrometre values of the CSV and GeoJSON follow the new slide's metadata, while the
pipeline's pixel parameters assume <v>.

With `--refine`, the clump bound in the file is a fixed area from the first slide's median
raw nucleus (an `atLeast` area bound on the `clumps` query). With `--merge-distance-um`, the
fragment bound is one too (an `atMost` area bound on the `fragments` query). On a slide with
other nucleus sizes, regenerate the file there with the script.

With `--seeds blob` the file holds four stages, five with `--refine`. Stages that an earlier run
in the other seeding mode left in the workspace are not in the file. The blob scales and the
seed floor in it are fixed values too: the floor was chosen for the first slide's staining, so
check it on the new slide.

The tile size is not in the file either. If the script printed a tile below 1024 px, the
chain's halo is wide, and the command-line tool, which uses the slide's own tile size or 1024 px,
may refuse the run as above the memory ceiling.

## 9. Troubleshooting

| Symptom | Likely cause | What to try |
|---|---|---|
| `0 nuclei`, and a warning about an implausible pixel size | TIFF dpi default read as the pixel size | `--pixel-size-um 0.25` (or the real value) |
| `no tissue found` | Wrong `--mode` (grey or unsaturated brightfield reads as no tissue), or an unusual background | Check `--mode`; restrict with `--roi`, which still needs tissue inside it |
| Far fewer nuclei than expected (brightfield) | Threshold too low: nuclei merge with stroma into large areas, which are then removed | Raise the threshold or change method (`percentile`, `multi-otsu`, or `fixed` around 0.6–1.0). Check `--max-nucleus-size-um` against the largest nuclei. |
| Faint nuclei missed | Threshold too high | `otsu`, a lower `--threshold-percentile`, `--threshold-cut 1`, or a lower fixed value |
| Small nuclei missed | `--nucleus-diameter-um` too large, so the opening removes them | Lower it, and `--marker-distance-um`, if given (lymphocytes are about 5–7 µm; 3 µm is permissive) |
| Large nuclei split into pieces | Marker distance too small for them | Raise `--nucleus-diameter-um` (for example 4) |
| Nuclei over-split with `--seeds blob` | `--nucleus-diameter-um` below the typical nucleus, so the blob scales are too small | Raise it to the typical nucleus diameter. `--seed-floor` does not help for large flat nuclei; it can remove extra seeds on weak texture. |
| Nuclei missing with `--seeds blob`, `pixels dropped` printed | No seed reaches them. Usually their blob response is not above `--seed-floor`. With `--keep-large-areas`, parts of a large area farther than the marker spacing from every seed are dropped too. At the edge of `--roi` or of the tissue, the seed may lie outside; a touching group can also go missing there with nothing printed. | Lower `--seed-floor` if it is above 0; drop `--keep-large-areas`; at an edge, give a wider `--roi` ([section 6.4](#64-blob-seeding---seeds-blob)) |
| Touching pairs that `--seeds blob` does not split | No clear intensity dip between the two nuclei | `--seeds distance`, or `--refine` (brightfield), with a lower `--clump-area-factor` if the pair is below 1.8 times the median area |
| One nucleus comes out as two | Two peaks in one nucleus | Raise `--blur-sigma-px` one step, for example to 2 (more blur can remove small or pale-rimmed nuclei); if it still gives two, raise `--marker-distance-um` a little ([section 6.5](#65-declumping---blur-sigma-px---marker-distance-um)) |
| Narrow nuclei vanished after raising `--marker-distance-um` | The distance also widens the opening, which removes nuclei narrower than about twice the distance | Lower it again |
| Large nuclei missing (brightfield) | Wider than `--max-nucleus-size-um`, so removed | Raise it (for example 20–25 for tumour nuclei) |
| The run fails at `segment.watershed` | `--keep-large-areas` with a large stained area, with distance seeding | Drop `--keep-large-areas` |
| `above the memory ceiling` naming a tile grown by the chain's halo | `--max-nucleus-size-um` so large at this pixel size that even the 256 px minimum tile does not fit | Lower `--max-nucleus-size-um` (see [section 6.1](#61-derived-pixel-parameters)) |
| `cannot tell the nuclear channel` | No single DAPI/Hoechst channel name | `--nuclear-channel <index or name>` |
| `cannot tell the SlideIO driver` | Unknown file extension | `--driver <SlideIO driver>` |
| `--overlay needs --roi` | A whole-slide overlay is not readable | Add `--roi`, or open `nuclei.geojson` in QuPath |
| Dark artefacts counted as nuclei | Black padding inside the slide reads as dense stain | Usually excluded by the tissue stage; otherwise restrict with `--roi` |

**Worked example.** MoNuSeg `TCGA-AO-A0J2-01A-01-BSA.tif` is a stroma-heavy 1000 × 1000 H&E
crop with about 380 annotated nuclei. Its TIFF reports 72 dpi, so the script warns and
assumes 0.25 µm, which is correct for MoNuSeg. A sweep against the annotations gave these
results:

- `fixed` 1.0 with `--nucleus-diameter-um 4 --max-nucleus-size-um 25`: 366 nuclei, F1 0.80.
- The default `multi-otsu` (classes 3, cut 2): 380 nuclei, F1 0.79.
- 2-class `otsu`: F1 0.64. It merges stroma into large areas, which are then removed.

```
python examples/nucleus_segmentation.py TCGA-AO-A0J2-01A-01-BSA.tif --workspace ws --out out \
    --pixel-size-um 0.25 --roi 0,0,1000,1000 --overlay
```

## 10. Option reference

| Option | Default | Description |
|---|---|---|
| `slide` | — | Slide file (positional) |
| `--driver` | from the extension | SlideIO driver: `SVS`, `NDPI`, `CZI`, `QPTIFF`, `OMETIFF`, `GDAL`, ... |
| `--scene` | 0 | Scene index |
| `--workspace` | required | Workspace directory; created or reused |
| `--out` | required | Output directory |
| `--roi x,y,w,h` | all the tissue | Region in level-0 pixels |
| `--pixel-size-um` | the slide's, else 0.25 | Level-0 pixel width in µm; also used for the micrometre values of the exports |
| `--mode` | by channel count | `brightfield` or `fluorescence` |
| `--threshold-method` | `multi-otsu` / `adaptive` | `fixed`, `otsu`, `multi-otsu`, `percentile`, `adaptive` |
| `--threshold-value` | 0.3 (brightfield fixed) | Cut-off for `fixed` |
| `--threshold-classes` | 3 | multi-otsu: 2–5 |
| `--threshold-cut` | classes − 1 | multi-otsu: boundary used |
| `--threshold-percentile` | 75 | percentile: 0–100 |
| `--threshold-offset` | 0.2 OD / 2 % of range | adaptive: how far above its window mean a nucleus pixel lies ([section 5.2](#52-the-adaptive-offset)) |
| `--hematoxylin-threshold` | — | Brightfield spelling of `--threshold-value` |
| `--nuclear-channel` | DAPI/Hoechst by name | Fluorescence: channel index or name |
| `--nuclear-threshold` | — | Fluorescence spelling of `--threshold-value` |
| `--nuclear-offset` | — | Fluorescence spelling of `--threshold-offset` |
| `--nucleus-diameter-um` | 3 | Smaller nucleus diameter; with `--seeds blob` the typical one |
| `--max-nucleus-size-um` | 15 | Largest nucleus width or height |
| `--remove-large-areas` / `--keep-large-areas` | remove | Brightfield: large-area removal on or off |
| `--min-area-um2` | 5 | Smallest nucleus kept |
| `--seeds` | `distance` | Where the watershed's seeds come from: `distance` (peaks of the distance transform) or `blob` (peaks of the stain's blob response) ([section 6.4](#64-blob-seeding---seeds-blob)) |
| `--seed-floor` | 0 | With `--seeds blob`: the blob response a seed must exceed, in optical density (brightfield) or pixel units (fluorescence); not negative |
| `--blur-sigma-px` | 1 | Sigma of the smoothing before the threshold and the watershed, in pixels; not used by the refinement stage ([section 6.5](#65-declumping---blur-sigma-px---marker-distance-um)) |
| `--marker-distance-um` | 0.6 × the nucleus radius | Two peaks at or below this distance are one nucleus; rounded down to whole pixels, at least 1. Also widens the opening ([section 6.5](#65-declumping---blur-sigma-px---marker-distance-um)) |
| `--refine` | off | Brightfield: refine the nuclei, splitting clumps ([section 6.3](#63-refinement---refine)) |
| `--clump-area-factor` | 1.8 | With `--refine`: a clump is at least this times the median area (above 1) |
| `--neck-ratio` | 0.85 | With `--refine`: largest cut width per narrower piece width kept as a split (0 to 1) |
| `--merge-distance-um` | off | With `--refine`: merge fragments at most this far apart, edge to edge; rounded to whole pixels, at least 1, and capped at the largest object refined |
| `--merge-bridge-fraction` | 0.5 | With `--merge-distance-um`: hematoxylin on the path across a gap per hematoxylin beside it needed to merge (0 to 1); touching fragments always merge |
| `--fragment-area-factor` | 0.5 | With `--merge-distance-um`: a fragment is at most this times the median area (below `--clump-area-factor`) |
| `--slide-id` | empty | Id written in the exports; not patient-identifying |
| `--overlay` | off | Write `nuclei_overlay.png` (needs `--roi` and Pillow) |

`python examples/nucleus_segmentation.py --help` prints the same list.
