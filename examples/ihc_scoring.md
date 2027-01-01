# ihc_scoring.py — user manual

`ihc_scoring.py` scores an immunohistochemistry (IHC) slide stained with hematoxylin and DAB
(3,3'-diaminobenzidine). It finds the nuclei, grows a cell around each, grades every cell by
its DAB stain and reports positivity, H-score and Allred score for each tissue region and for
the slide.

It is an example of the library's scoring chain, not a validated assay. Its default cut-offs
are a starting point; see [section 5](#5-choosing-the-cut-offs).

> **Data protection.** Slide paths and the slide id end up in logs and export files. Keep
> them in storage covered by your deployment's HIPAA Security Rule and GDPR controls, and
> choose a `--slide-id` that does not identify a patient.

---

## 1. Requirements

- The `slideio` wheel the package pins (2.11.1), then the `slideio-processor` wheel; see the
  repository's README for how to install them.
- NumPy, which comes with `slideio`.
- A brightfield RGB scene. The script refuses any other channel count.
- `nucleus_segmentation.py` in the same directory: the script uses its functions.

## 2. Quick start

Try a small region first. A full-resolution run over a whole 40x slide reads the tissue twice,
once for the nuclei and once for the cells, and takes minutes.

```
# A 1000 x 1000 region
python examples/ihc_scoring.py slide.svs --workspace ws --out out --roi 2200,4500,1000,1000

# The whole tissue of the slide
python examples/ihc_scoring.py slide.svs --workspace ws --out out

# The same workspace with other cut-offs: only the classification and the scores run again
python examples/ihc_scoring.py slide.svs --workspace ws --out out --cutoffs 0.2,0.45,0.75
```

Keep `--roi` the same between runs of one workspace. Another region is another nuclei stage,
and everything after the tissue detection runs again. The tissue stage ignores `--roi` and only
nuclei and cells are restricted to it, so a tissue row's scores cover only the cells inside it.

## 3. What the script does

### 3.1 Layers

```
tissue            the tissue regions; the scores are stored on them
└── cells         one cell per nucleus
    └── nuclei    the detected nuclei
```

### 3.2 Stages

| Stage | What it does |
|---|---|
| `tissue` | `segment.tissue_detect` at the first level that is at least 32x downsampled, as in `nucleus_segmentation.py` |
| `nuclei` | The H&E chain of [nucleus_segmentation.py](nucleus_segmentation.md#3-what-the-script-does) at full resolution inside the tissue, with two changes (below) |
| `cells` | `pixel.stain_deconvolution`, then `segment.expand_cells`, which grows each nucleus by `--cell-radius-um`, by distance or, with `--cell-growth propagation`, along the cheapest path over the hematoxylin plane ([section 3.4](#34-growth-mode---cell-growth---cell-intensity-weight)), and measures its compartments, with `--membrane-width-um` the membrane too ([section 3.5](#35-membrane---membrane-width-um---membrane-threshold)) |
| `classify` | `object.threshold_classes`: each cell is `negative`, `weak`, `moderate` or `strong` by the mean DAB of its `--compartment`: `nucleus`, `cytoplasm`, `cell` or `membrane` |
| `score` | `object.score`: cells, positive cells, positivity, H-score and Allred score of each tissue region |
| `relate` | Only with `--tissue-distance`. `object.relate`: each cell gets its tissue region as its parent, and its distance to the tissue edge ([section 3.7](#37-tissue-distance---tissue-distance)) |
| `neighbours` | Only with `--neighbour-radius-um`. `object.neighbours`: the cells within the radius of each cell, edge to edge, or with `--neighbour-class` only those of that class ([section 3.6](#36-neighbours---neighbour-radius-um---neighbour-class)) |
| `density` | Only with `--density`. `object.density`: the number of cells in each square of the given side, as a raster ([section 3.8](#38-density---density)) |

The `nuclei` chain differs from the H&E chain in two places:

- **Stain vectors.** `pixel.stain_deconvolution` separates hematoxylin and DAB (Ruifrok and
  Johnston 2001), not hematoxylin and eosin.
- **Hematoxylin plus DAB.** `pixel.math` then adds the DAB plane, and the nuclei are found on
  the sum. A strongly positive nucleus can show no hematoxylin under its DAB, so the
  hematoxylin plane alone would miss the very cells the score counts.

Because the sum holds all the DAB, a stain outside the nuclei (membrane, cytoplasm or
background DAB) also passes the threshold when it is dense enough. Such an area can then be
counted as a nucleus, or removed together with the nuclei touching it. Check `cells.geojson`
over the slide image before trusting a score of a marker that is not nuclear.

### 3.3 Compartments

`segment.expand_cells` splits each cell into its **nucleus** and the **cytoplasm**, the ring of
up to `--cell-radius-um` around it, and records the mean DAB of the nucleus, the cytoplasm and
the whole **cell**. `--compartment` picks the one that is graded: `nucleus` for a nuclear marker
such as Ki-67, `cytoplasm` or `cell` for others. The cell is an approximation grown from the
nucleus, not a segmentation of the cell body.

With `--membrane-width-um` there is a fourth compartment, the **membrane**: a band of that width
along the cell's edge, outside the nucleus. The cytoplasm then excludes the band, so the
`cytoplasm.*` measurements change. The nucleus and the whole cell do not.
`--compartment membrane` grades the band.

### 3.4 Growth mode (`--cell-growth`, `--cell-intensity-weight`)

`--cell-growth` decides how a nucleus becomes a cell:

- **`distance`** (default) gives each pixel within `--cell-radius-um` to the nearest nucleus,
  whatever the tissue looks like there. A cell can reach into bare glass, and two neighbours
  meet halfway between their nuclei.
- **`propagation`** gives each pixel to the nucleus with the cheapest path to it. A step costs its
  length, and more where the hematoxylin optical density changes. A path that costs more than the
  radius is not taken, so a cell never reaches further than `--cell-radius-um`. An optional ceiling
  keeps dense stain, such as the soft edge of a dark nucleus, from adding to the cost.

```
python examples/ihc_scoring.py slide.svs --workspace ws --out out \
    --roi 2200,4500,1000,1000 --cell-growth propagation --cell-intensity-weight 120 \
    --cell-intensity-ceiling 0.05
```

The 120 and the 0.05 only show the syntax. The weight has no default and must be given. The
ceiling can be left out.

**What the path reads.** Only the hematoxylin plane, not the DAB. With enough weight, unstained
gaps, lumina and the tissue edge stop a cell, and the border between two nuclei falls on the
palest line between them. A nucleus that lies directly against the glass is the exception, see
below. The counterstain is faint outside the nuclei, so the weights are large.

**`--cell-intensity-weight`** is in pixels per unit of hematoxylin optical density: how many
pixels of path a change of 1 costs. Start from

    w ≈ R / (2 · contrast)

with R the radius in pixels (`--cell-radius-um` divided by the pixel size) and contrast the
hematoxylin optical density of the cytoplasm minus that of the gap. For a gap of bare glass the
contrast is the cytoplasm's own value.

- This weight puts the border between two neighbours on the gap. It does not stop every cell at
  the tissue edge: a nucleus close to the edge can still grow a little beyond it. From
  R / contrast on, crossing into the gap costs more than the whole radius, unless the nucleus
  touches it.
- Where a nucleus touches a gap, the step into it is free of the extra cost. The border with a
  neighbour across the gap can then need up to twice the rule's weight, R / contrast.
- A nucleus whose detected outline lies directly against bare glass grows into it at any weight. The
  first step is free, and the glass beyond is even, so nothing more is charged. Where the stain
  fades into the glass over a few pixels, a higher weight still holds the cell back.
- The weight is not the way to make cells smaller. How far a cell reaches in even tissue is
  set by `--cell-radius-um`.
- A very large weight makes any change in the cytoplasm cost more than the radius. The cell then
  stays on its nucleus, and `--compartment cytoplasm` has little to read.

**`--cell-intensity-ceiling`** is a hematoxylin optical density. For the cost of the path only, a
pixel above it counts as the ceiling. Stain denser than the ceiling then never costs more than the
length of the path, and a paler gap still does. Without the option nothing is capped.

- Set it at the cytoplasm's typical hematoxylin. `cytoplasm.plane.0.mean` in `cells.csv` of a
  distance run gives a rough value: the ring can hold glass, which lowers it, and the edge of the
  nucleus, which raises it.
- Soft-edged blue nuclei raise it most. Prefer the values of positive cells whose nuclei show little
  hematoxylin, if there are any. Otherwise start from the lower values.
- Too high a ceiling still charges part of the nucleus's edge, and the cells stay too small.
- Too low a ceiling takes contrast from the gaps. At or below the gap's own value the weight does
  nothing.
- It changes the growth only. The measurements are taken from the plane as it is, and pixels
  without a finite value still block a path.

**Dark nuclei.** The step out of a detected nucleus costs only its length, so the stain inside the
outline does not hold the cell back. Stain just outside the outline does. Where a nucleus fades
out over a few pixels, or the detected outline is smaller than the nucleus, the path pays for
that fall. Without a ceiling, a dark blue nucleus with a soft edge can therefore keep its cell close
to its outline at the rule's weight. The few cytoplasm pixels left are then mostly the nucleus's own
edge. Negative nuclei are the blue ones, so this can affect them more than the positive ones. A
ceiling at the cytoplasm's hematoxylin takes that charge away.

**Measured.** These are synthetic, noise-free slides; no real slide was measured. The pixel size
is 1 µm, the radius 12 px and the tissue's hematoxylin optical density 0.051, on glass at 0. The
rule gives 12 / (2 · 0.051) ≈ 117. Nucleus A lies 5 px from the left edge of the tissue, which
starts at x = 50. Nuclei B and C lie either side of a white line at x = 312 and 313.

On the first slide the nuclei are brown, with the hematoxylin of the tissue around them:

| `--cell-growth` | Weight | A's left edge (x) | A's `cytoplasm.area` | White line |
|---|---|---|---|---|
| `distance` | — | 43 | 816 | all B's |
| `propagation` | 117 | 49 | 665 | neither cell's |
| `propagation` | 469 | 50 | 654 | neither cell's |
| `propagation` | 1000 | 50 | 654 | neither cell's |

- By distance, A takes 7 px of glass. At the rule's weight it takes 1, and at 469 none.
- The border between B and C is on the line from the rule's weight on.
- With A moved 5 px to the left, its detected outline touches the glass. Its cell then holds 227
  pixels of glass at 117, 469 and 1000 alike, against 265 by distance. One pixel further from the
  glass, it stops at the tissue edge at 469.

The second slide has the same geometry with blue nuclei, hematoxylin 0.92. The third is the second
blurred by 1 px, so that the nuclei have a soft edge. The table gives A's `cytoplasm.area` without
a ceiling and with `--cell-intensity-ceiling 0.051`, the tissue's own value:

| `--cell-growth` | Weight | Sharp edge | Sharp edge, ceiling | Soft edge | Soft edge, ceiling |
|---|---|---|---|---|---|
| `distance` | — | 816 | — | 816 | — |
| `propagation` | 14 | 726 | 773 | 624 | 775 |
| `propagation` | 117 | 631 | 676 | 60 | 706 |
| `propagation` | 234 | 621 | 665 | 52 | 661 |
| `propagation` | 469 | 621 | 665 | 52 | 651 |

- With a sharp edge and no ceiling the blue cells have the same bounding boxes as the brown ones at
  117 and 469. With the ceiling their areas are those of the brown cells with the same ceiling, 676
  and 665.
- With a soft edge and no ceiling A is almost only its nucleus at 117. At 14 it still grows, but
  that weight is too low for the white line: B's cell reaches across it.
- With the ceiling the soft-edged A has its cytoplasm back at every weight.
- With the soft-edged A moved 5 px to the left, against the glass, and the ceiling, its cell reaches
  x = 43 at 117 and x = 48 at 469. The weight does count there.
- The blur also fills the white line, to a hematoxylin of about 0.018. Its contrast is then lower
  and 117 is below the rule's weight: B's cell takes the line, and C's starts behind it. At 234 the
  line is neither cell's.
- On the brown slide the cells stop at the glass and the line as before. At 117 A grows from 665
  to 676, because 0.051 is just below the tissue's exact value. With 0.052 the cells are those
  without a ceiling.
- On the soft slide `cytoplasm.plane.0.mean` of the distance run is 0.071 to 0.081, not 0.051. With
  its median, 0.078, as the ceiling, A has 578 at 117 and 371 at 234.

**How to choose.** Compare settings on `cells.geojson` over the same region of the slide. Tune the
growth without `--membrane-width-um`, or with the same width in every run. With a width, the
`cytoplasm.*` measurements exclude the band.

1. Keep `distance` unless cells visibly reach into glass or across gaps.
2. Read the cytoplasm's hematoxylin from `cytoplasm.plane.0.mean` in `cells.csv` of a distance run.
   It is a rough value: the ring can hold glass and the edge of the nucleus.
3. Run `propagation` with the weight of the rule. Its contrast comes from the same rough value, and
   too high a value gives too low a weight. Compare `cytoplasm.area` with the distance run, for
   negative and positive cells separately.
4. If negative (blue) cells have lost most of their cytoplasm and positive cells have not, set
   `--cell-intensity-ceiling` at the cytoplasm's hematoxylin from step 2 and re-run. If they are
   still much smaller than the positive ones, the value was too high: lower it a little.
5. If cells still enter the gaps, raise the weight, up to about twice. Do not judge by nuclei that lie
   directly against the glass: their cells can enter it at any weight. If raising the weight changes
   nothing for the other cells either, the ceiling is too low: raise it.
6. Compare `cytoplasm.area` again. If cells have lost most of their cytoplasm, lower the weight. If
   no setting keeps the cytoplasm and stops at the gaps, use `distance`.

### 3.5 Membrane (`--membrane-width-um`, `--membrane-threshold`)

```
python examples/ihc_scoring.py slide.svs --workspace ws --out out \
    --roi 2200,4500,1000,1000 --membrane-width-um 1 --compartment membrane
```

**The band.** The width is converted to whole pixels, W, at least 1, and the script prints it as
`membrane: <n> px`. A pixel of a cell outside its nucleus is membrane when the centre of some
pixel that is not the cell's lies within W + 1/2 pixels of its own. Every such pixel counts: a
neighbouring cell, ground that the cell did not grow into, a hole in the cell or the edge of the
slide. The tissue outline does not cut a cell. By distance, a cell at the tissue edge can reach
into the glass, and its band there reads as unstained. The band is the rim of the cell as it was
grown, not a detected membrane. `cells.csv` carries `membrane.area`, `membrane.plane.0.mean`
(hematoxylin), `membrane.plane.1.mean` (DAB) and `membrane.completeness`.

**Completeness.** The band is divided into 36 sectors of 10° around the centre of the nucleus. A
sector counts as stained when its mean DAB reaches `--membrane-threshold`.
`membrane.completeness` is the share of stained sectors among those that hold band pixels, from 0
to 1. It is 0 for a band where no sector reaches the threshold. It is empty for a cell with no
band pixel. Such a cell also has no `membrane.plane.1.mean`. With `--compartment membrane` it gets
no class. It counts in `score/ki67.unclassified` and not in the positivity.

**Worked example.** A synthetic, noise-free slide with 1 µm pixels holds three nuclei, all brown.
A has a full DAB ring around it, B a half ring and C none. Each ring lies at the edge of the cell
that `--cell-radius-um 12` grows. The nucleus has 93 pixels and the cell 909. With
`--membrane-width-um 3` the band takes 300 of the 816 pixels outside the nucleus and leaves 516 as
cytoplasm. The classes are those of `--compartment membrane` with the default cut-offs.

| Cell | Ring | `membrane.completeness` | `membrane.plane.1.mean` | Class |
|---|---|---|---|---|
| A | full | 1.0 | 0.505 | `moderate` |
| B | half | 0.5 | 0.296 | `weak` |
| C | none | 0.0 | 0.097 | `negative` |

A is not `strong`, because 120 of its 300 band pixels are plain tissue.

**Choosing the radius.** The band lies inside the edge of the grown cell. A neighbour sets that
edge, or `--cell-radius-um` does. With `propagation` a change in hematoxylin can also stop the cell
earlier. The radius counts from the nucleus's edge, not its centre: a nucleus of radius about 5 px
with a radius of 12 px reaches about 17 px from the centre. Set the radius so that the cell reaches
the visible membrane, and check the outlines in `cells.geojson` against the stain. A complete ring
inside or outside the band can score 0, like no
ring. On a synthetic slide like the one above, a full ring 9 to 11 px from the centre of the nucleus
scored 0 and was `negative` with `--cell-radius-um 12` and `--membrane-width-um 3`. The band lies
about 15 to 17 px from the centre there.

**Choosing the width.** Set it at the membrane's thickness on the slide, about 0.5 to 1 µm. That
is 2 to 4 px at 0.25 µm per pixel. A wider band takes in cytoplasm and dilutes the stain. A band
wider than the cytoplasm leaves none: `cytoplasm.area` is 0. With `--compartment cytoplasm` such a
cell gets no class. The limit is 32 px, and the script refuses a width above it.

**Choosing the threshold.** Set `--membrane-threshold` between the DAB of the membrane in negative
and in positive cells. `membrane.plane.1.mean` in `cells.csv` gives both. Do not set it at the
positive value: a ring whose sectors sit at the threshold scores about one half. The default, 0.15,
does not follow `--cutoffs`.

**The grade does not use completeness.** It is recorded only, because a grade that combines the
ring's completeness with its intensity needs an object rule over two measurements, which the
classify stage does not have yet.

### 3.6 Neighbours (`--neighbour-radius-um`, `--neighbour-class`)

```
python examples/ihc_scoring.py slide.svs --workspace ws --out out \
    --roi 2200,4500,1000,1000 --neighbour-radius-um 10 --neighbour-class strong
```

With `--neighbour-radius-um` a `neighbours` stage records four figures on each cell. `cells.csv`
holds them in these columns:

| Column | Meaning |
|---|---|
| `neighbours/neighbours.count` | Cells within the radius. The cell itself is not counted. |
| `neighbours/neighbours.touching` | Those at distance 0 |
| `neighbours/neighbours.distance.um` | Edge-to-edge distance to the nearest of them, in micrometres |
| `neighbours/neighbours.centroidDistance.um` | Centroid distance to that same cell, in micrometres |

The workspace also stores both distances in level-0 pixels. `cells.csv` holds the micrometre values
only. The count and the touching count are recorded for every cell with an outline. The distances
are recorded only when the count is above 0. When no cell has a neighbour, `cells.csv` has no
`neighbours/neighbours.distance.um` and no `neighbours/neighbours.centroidDistance.um` column. Once a
run has recorded them, the columns named `neighbours.*`, without `neighbours/`, exist and are empty.

**The radius** is measured edge to edge, from one cell's outline to the other's. It is not the
distance between nuclei. A cell reaches at most `--cell-radius-um` beyond its nucleus. Two nuclei
of neighbouring cells can therefore lie up to the radius plus twice the cell radius apart.

**Touching cells.** Grown cells share borders where they meet. A cell that touches a counted cell
has a `touching` count above 0 and a distance of 0. In dense tissue the distance therefore says
little without `--neighbour-class`. With a class it is 0 only for a cell that touches a cell of that
class. A very small radius counts in effect only the touching cells.

**Regions.** With `--roi` the workspace holds only the cells of the region. A cell near its edge can have
neighbours outside that are not counted, so its count can be too low.

**The class.** `--neighbour-class` counts only the cells that the `classify` stage put in that
class. The cells that get the figures can be of any class. A class that no cell has gives 0 in the
count and the touching count.

After the scores the script prints the mean count over the cells, for example
`neighbours: mean 2.41 within 10 um`. It prints `neighbours: no cells` when there is no cell.

The rule is defined in the library's `docs/algorithms/neighbours.md`
([neighbour queries](../extern/slideio-processor/docs/algorithms/neighbours.md)).

### 3.7 Tissue distance (`--tissue-distance`)

```
python examples/ihc_scoring.py slide.svs --workspace ws --out out \
    --roi 2200,4500,1000,1000 --tissue-distance
```

With `--tissue-distance` a `relate` stage runs `object.relate` over the cells and the tissue
regions. It does two things.

- **The parent edge.** A cell that a tissue region holds gets that region as its parent. The edge
  is what `ws.summarise(layer="cells", group_by="parent")` and the attachment filter of
  `ws.objects` see, for example `attachment=AttachmentFilter.ATTACHED_ONLY`. `cells.csv` does not
  carry it, because the CSV export writes no parent column.
- **The figures.** Each cell records whether a region holds it and how far it is from the edge of
  the tissue. `cells.csv` holds them in these columns:

| Column | Meaning |
|---|---|
| `relate/tissue.inside` | 1 when a tissue region holds the cell, else 0 |
| `relate/tissue.distance.um` | Distance from the cell's outline to the region's boundary, in micrometres |
| `relate/tissue.centroidDistance.um` | Distance from the cell's centroid to the same boundary, in micrometres |

The columns named `tissue.*`, without `relate/`, also exist and are empty.

The distances are positive inside and negative outside. Both signs follow the cell's anchor pixel,
described below. The workspace also stores both distances in level-0 pixels. The boundary includes
the edges of holes in the tissue. The distances are no more exact than the tissue outline, which is
drawn on a downsampled level of the slide where it has one ([section 3.2](#32-stages)). At 32x
and 0.25 µm per pixel, one pixel of that level is 8 µm.

**Inside and the edge.** A region holds a cell when it contains the cell's anchor pixel, the
leftmost pixel of its top row. The cells grow from nuclei found inside the tissue, so most cells are
inside and their distance is positive. A cell that the boundary cuts has distance 0. A cell whose
top row grew out of the tissue has its anchor outside. It has `inside` 0, distance 0 and
no parent. Its centroid distance is then negative, even when its centroid lies inside the tissue.

After the scores the script prints one line. This one is from a synthetic picture of three cells:

```
tissue: 3 cells in 1 regions, distance to the edge mean 88.0 um, nearest 0.0 um
```

The first two figures count the cells with a parent, and the regions that are their parents. The
mean and the nearest are of `relate/tissue.distance.um` over those attached cells only. A cell whose
anchor pixel lies outside the tissue polygon is left out of the line but keeps its row figures in
`cells.csv`: `relate/tissue.inside` 0 and its signed distances. The script prints
`tissue: no cells` when no cell is attached.

**Regions.** With `--roi`, the cells come only from the region given, but the tissue stage covers
the whole slide. The distance is to the tissue edge, not to the edge of `--roi`.

The rule is defined in the library's `docs/algorithms/relate.md`
([relating objects to regions](../extern/slideio-processor/docs/algorithms/relate.md)).

### 3.8 Density (`--density`)

```
python examples/ihc_scoring.py slide.svs --workspace ws --out out --density 100
```

With `--density 100` a `density` stage runs `object.density` over the cells. It cuts the scene
into squares of 100 µm and counts the cells in each. The counts go to the raster `density` of the
workspace and to `density.tif`.

- **One sample per square.** The TIFF is the grid itself, not an image of the slide's size. Its
  first sample is the square at the scene's origin.
- **All cells.** Every class is counted, so new cut-offs leave the grid up to date.
- **Which square.** A cell counts in the square that holds its anchor pixel, the leftmost pixel
  of its top row. A cell on a border is counted once.
- **The side.** It is rounded to whole level-0 pixels. The squares of the last row and column can
  reach past the scene, and their counts are not scaled up.
- **Regions.** The grid covers the whole scene. With `--roi` the squares outside the region hold 0.
- **Counts, not a density per area.** Divide by the area of a square for cells per mm². A square
  that is only partly tissue holds fewer cells.

From Python, `ws.read_raster("density")` returns the same grid as a NumPy array.

## 4. Output

Everything goes to `--out`, which is created if it is missing.

| File | Contents |
|---|---|
| `cells.geojson` | One polygon per cell in level-0 pixel coordinates. QuPath and slideio-view can import it. |
| `cells.csv` | One row per cell with its measurements, among them `nucleus.plane.1.mean` (DAB) and the class in `classify/class`; with `--tissue-distance` also the `relate/tissue.*` columns ([section 3.7](#37-tissue-distance---tissue-distance)); with `--neighbour-radius-um` also the `neighbours/neighbours.*` columns ([section 3.6](#36-neighbours---neighbour-radius-um---neighbour-class)) |
| `tissue.csv` | One row per tissue region, with its scores in `score/ki67.cells`, `.unclassified`, `.positive`, `.positivity`, `.h_score` and `.allred` (with `--prefix` in place of `ki67`) |
| `density.tif` | Only with `--density`: one sample per square, the number of cells in it, as 64-bit floating point ([section 3.8](#38-density---density)) |
| `ihc_pipeline.json` | The five stages, or up to eight when the workspace holds a `relate`, a `neighbours` or a `density` stage, and the exports as a pipeline file for `slideio-processor run` |

The columns of `tissue.csv` without `score/` (`ki67.cells` and so on) are empty. Positivity is a
fraction from 0 to 1 in the file.

The pixel parameters in the pipeline file follow from this slide's pixel size. Regenerate it for
slides scanned at another resolution, and pass `--pixel-size-um` to `slideio-processor run` when
this script printed `(override)`.

Console output of the first run looks like this (the numbers are illustrative). The stages
`classify`, `score`, `relate`, `neighbours` and `density` write no objects, so they report 0
objects written. Beside it stands the number they annotated: the cells for `classify`, `relate`
and `neighbours`, the tissue regions for `score`. `relate` also writes the parent edges.
`density` records nothing on the cells: its number is the cells it counted into the grid.

```
pixel size: 0.25 um (from the slide)
threshold: multi-otsu, 3 classes, cut 2
tile: 1024 px (nuclei chain halo 235 px)
stage tissue: 1 objects written
stage nuclei: 380 objects written
stage cells: 380 objects written
stage classify: 0 objects written, 380 objects annotated
stage score: 0 objects written, 1 objects annotated
negative: 260 cells
weak: 60 cells
moderate: 40 cells
strong: 20 cells
cells: 380
positive: 120
positivity: 31.6%
h_score: 52.6
allred: 5
wrote out/cells.geojson, cells.csv, tissue.csv, ihc_pipeline.json
```

With `--tissue-distance` the output also holds these lines, the first after the `stage score` line
and the second after the `allred` line. They are from a synthetic picture of three cells:

```
stage relate: 0 objects written, 3 objects annotated
tissue: 3 cells in 1 regions, distance to the edge mean 88.0 um, nearest 0.0 um
```

With `--neighbour-radius-um 10` the output also holds these lines, the first after the
`stage score` line and the second after the `allred` line (the numbers are illustrative):

```
stage neighbours: 0 objects written, 380 objects annotated
neighbours: mean 2.41 within 10 um
```

With `--density` the output also holds this line after the `stage score` line, and the last line
names `density.tif` too (the numbers are illustrative):

```
stage density: 0 objects written, 380 objects annotated
```

The figures after the class counts are the **slide total** over all cells. `positivity`,
`h_score` and `allred` are left out when no cell is classified. Progress goes to stderr.

## 5. Choosing the cut-offs

`--cutoffs a,b,c` are three ascending DAB optical densities. A cell's value is
`<compartment>.plane.1.mean`, the mean DAB optical density of the compartment:

| Class | Mean DAB | Grade |
|---|---|---|
| `negative` | below a | 0 |
| `weak` | a to below b | 1+ |
| `moderate` | b to below c | 2+ |
| `strong` | c and above | 3+ |

The defaults are 0.15, 0.4 and 0.7. **Calibrate them for each marker, scanner and staining
protocol**, against slides a pathologist has read. Optical density depends on the scanner's
colour response, the section thickness and the chromogen's development time. DAB does not obey
the Beer-Lambert law strictly, so dark values are not proportional to the amount of antigen.

To calibrate, look at the distribution of `nucleus.plane.1.mean` (or the chosen compartment)
in `cells.csv`, then re-run with new cut-offs on the same workspace. Only `classify` and
`score` run again, and `neighbours` when `--neighbour-class` is set.

The figures are defined in the library's
[scoring document](../extern/slideio-processor/docs/algorithms/scoring.md):

- **positivity** is the share of classified cells that are `weak` or above;
- **H-score**, 0 to 300, weights each cell by its grade;
- **Allred score**, 0 to 8, adds a proportion score and an intensity score.

The published Allred intensity score is a reader's estimate of the average intensity of the
positive cells. Here it is computed from the binned cells, so it is the library's definition,
not the published one, and it depends on the cut-offs.

## 6. Workspace and re-runs

`--workspace` is created when it is missing and reused when it exists. A stage with unchanged
parameters keeps its result (`stage cells: up to date`). A changed stage runs again, and so do
the stages that depend on it.

| You change | Stages that run again |
|---|---|
| `--cutoffs`, `--compartment` | `classify`, `score`, and `neighbours` when `--neighbour-class` is set |
| `--prefix` | `score` |
| `--membrane-width-um` (when its pixel count changes), `--membrane-threshold` | `cells`, `classify`, `score` |
| `--cell-radius-um`, `--cell-growth`, `--cell-intensity-weight`, `--cell-intensity-ceiling` | `cells`, `classify`, `score` |
| a threshold option, `--nucleus-diameter-um` (when the derived pixel sizes change) | `nuclei`, `cells`, `classify`, `score` |
| `--roi`, `--pixel-size-um` | the stages whose parameters or input change |
| `--tissue-distance` | `relate` |
| `--neighbour-radius-um`, `--neighbour-class` | `neighbours` |
| `--density` | `density` |

With `--tissue-distance`, `relate` also runs again whenever `cells` does. With
`--neighbour-radius-um`, `neighbours` also runs again whenever `cells` does. With `--density`,
`density` does too.

When you remove `--density`, the workspace keeps the `density` stage and its raster, and the
pipeline file keeps the stage. No `density.tif` is written. A file of that name from an earlier
run stays in `--out` as it was, so after a new run of `cells` it is outdated.

When you remove `--neighbour-radius-um`, the workspace keeps the `neighbours` stage and `cells.csv`
keeps its filled columns. The stage does not run without the option. It becomes stale when `cells`
runs again, or, if it counted one class, when `classify` runs again. A new run of `cells` discards
the old figures with the old cells, so the `neighbours/neighbours.*` columns are then missing. After
a new run of `classify` alone the columns hold the counts of the old classes. For a stale stage the
script prints this to stderr:

```
neighbours stage is stale: its figures in cells.csv are outdated or missing; pass --neighbour-radius-um to refresh them
```

When you remove `--tissue-distance`, the workspace keeps the `relate` stage in the same way, with
its columns and parent edges. New cut-offs leave it up to date. It becomes stale when `cells` runs
again, and the `relate/tissue.*` columns are then missing. The script then prints this to stderr:

```
relate stage is stale: its figures in cells.csv are outdated or missing; pass --tissue-distance to refresh them
```

New cut-offs do not change the `cells` stage, with or without a membrane width. When you remove the
width, `cells.csv` of the same workspace keeps the `membrane.*` columns, with empty fields.

Use a separate workspace for each slide and scene.

## 7. Troubleshooting

| Symptom | Likely cause | What to try |
|---|---|---|
| `no tissue found` | Unusually pale or unsaturated staining, or a wrong pixel size | Check `--pixel-size-um` and the region given with `--roi` |
| `cells: 0`, and the warning `the slide reports an implausible pixel size (... um)` | TIFF dpi default read as the pixel size | `--pixel-size-um 0.25` (or the real value) |
| Pale negative nuclei missed | Threshold too high, often because dark DAB nuclei raise it | A lower `--hematoxylin-threshold`, or `--threshold-method percentile` |
| Stroma or cytoplasm counted as nuclei | Threshold too low, or DAB outside the nuclei | A higher `--hematoxylin-threshold` |
| Large nuclei missing | Nuclei wider than 15 um are removed by the chain | No option here; see `--max-nucleus-size-um` of `nucleus_segmentation.py` |
| A cell reaches into unstained tissue or across a gap | Growth by distance does not look at the tissue | `--cell-growth propagation` with a weight from [section 3.4](#34-growth-mode---cell-growth---cell-intensity-weight). No weight stops a cell whose nucleus lies directly against bare glass |
| Cells barely larger than their nuclei in propagation mode | Dark or soft-edged nuclei, whose own stain is charged; otherwise a weight too large for the tissue | For dark or soft-edged nuclei `--cell-intensity-ceiling` at the cytoplasm's hematoxylin ([section 3.4](#34-growth-mode---cell-growth---cell-intensity-weight)); for the rest a lower `--cell-intensity-weight` |
| `membrane.completeness` is 0 on cells with a visible ring | The band misses the ring because of the cell radius, or the threshold is too high | Check `--cell-radius-um` and `--membrane-threshold` ([section 3.5](#35-membrane---membrane-width-um---membrane-threshold)) |
| `relate stage is stale: ...` | The workspace keeps a `relate` stage from an earlier run, and `cells` ran again since | Pass `--tissue-distance` ([section 6](#6-workspace-and-re-runs)) |
| `neighbours stage is stale: ...` | The workspace keeps a `neighbours` stage from an earlier run, and `cells` or `classify` ran again since | Pass `--neighbour-radius-um`, and `--neighbour-class` if you used it ([section 6](#6-workspace-and-re-runs)) |
| Positivity differs from a reader's | Cut-offs not calibrated, or the wrong compartment | [Section 5](#5-choosing-the-cut-offs) |
| `IHC scoring needs an RGB scene` | Grey or multichannel scene | Pick the brightfield scene with `--scene` |
| `cannot tell the SlideIO driver` | Unknown file extension | `--driver <SlideIO driver>` |

## 8. Option reference

| Option | Default | Description |
|---|---|---|
| `slide` | — | Slide file (positional) |
| `--driver` | from the extension | SlideIO driver: `SVS`, `NDPI`, `CZI`, `GDAL`, ... |
| `--scene` | 0 | Scene index |
| `--workspace` | required | Workspace directory; created or reused |
| `--out` | required | Output directory |
| `--roi x,y,w,h` | all the tissue | Region in level-0 pixels |
| `--pixel-size-um` | the slide's, else 0.25 | Level-0 pixel width in µm |
| `--slide-id` | empty | Id written in the exports; not patient-identifying |
| `--cutoffs a,b,c` | 0.15,0.4,0.7 | DAB optical-density cut-offs ([section 5](#5-choosing-the-cut-offs)) |
| `--compartment` | `nucleus` | `nucleus`, `cytoplasm`, `cell` or `membrane`: where the DAB is read; `membrane` requires `--membrane-width-um` |
| `--cell-radius-um` | 3.0 | How far a cell reaches beyond its nucleus; the upper limit with `--cell-growth propagation` |
| `--cell-growth` | `distance` | `distance` or `propagation`: how a cell grows from its nucleus ([section 3.4](#34-growth-mode---cell-growth---cell-intensity-weight)) |
| `--cell-intensity-weight` | required with `propagation` | Cost of a change in hematoxylin, in pixels per unit of optical density; at least 0; refused with `distance` |
| `--cell-intensity-ceiling` | none | With `propagation`, optional: hematoxylin optical density above which denser stain costs no more along the path; set it at the cytoplasm's typical value; any finite number; refused with `distance` |
| `--membrane-width-um` | none | Width of the membrane band in µm; positive; at most 32 px after conversion, at least 1 px; with it `cytoplasm.*` exclude the band ([section 3.5](#35-membrane---membrane-width-um---membrane-threshold)) |
| `--membrane-threshold` | 0.15 | DAB optical density that a sector's mean must reach to count as stained, for `membrane.completeness`; any finite number; refused without `--membrane-width-um` |
| `--tissue-distance` | off | Adds the `relate` stage: each cell's tissue region as its parent and its distance to the tissue edge ([section 3.7](#37-tissue-distance---tissue-distance)) |
| `--neighbour-radius-um` | none | Radius in µm, edge to edge, within which a cell is a neighbour; positive; adds the `neighbours` stage ([section 3.6](#36-neighbours---neighbour-radius-um---neighbour-class)) |
| `--neighbour-class` | all cells | One of `negative`, `weak`, `moderate`, `strong`: count only the cells of that class; refused without `--neighbour-radius-um` |
| `--density UM` | none | Side in µm of the squares of a density grid of cells; positive; adds the `density` stage and `density.tif` ([section 3.8](#38-density---density)) |
| `--prefix` | `ki67` | Prefix of the score columns |
| `--threshold-method` | `multi-otsu` | How the nucleus threshold is set; the methods are those of [nucleus_segmentation.py](nucleus_segmentation.md#5-choosing-the-threshold) |
| `--hematoxylin-threshold` | — | Fixed nucleus cut-off; here in the optical density of hematoxylin **plus DAB** |
| `--nucleus-diameter-um` | 3 | Smaller nucleus diameter |

The largest nucleus is fixed at 15 um, the default of `--max-nucleus-size-um` in
`nucleus_segmentation.py`. It caps the nucleus a cell may grow from: the nuclei stage removes
wider areas, and `segment.expand_cells` grows no cell from a wider nucleus.

`python examples/ihc_scoring.py --help` prints the same list.
