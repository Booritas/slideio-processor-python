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
| `cells` | `pixel.stain_deconvolution`, then `segment.expand_cells`, which grows each nucleus by `--cell-radius-um` and measures its compartments |
| `classify` | `object.threshold_classes`: each cell is `negative`, `weak`, `moderate` or `strong` by the mean DAB of its `--compartment` |
| `score` | `object.score`: cells, positive cells, positivity, H-score and Allred score of each tissue region |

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

## 4. Output

Everything goes to `--out`, which is created if it is missing.

| File | Contents |
|---|---|
| `cells.geojson` | One polygon per cell in level-0 pixel coordinates. QuPath and slideio-view can import it. |
| `cells.csv` | One row per cell with its measurements, among them `nucleus.plane.1.mean` (DAB) and the class in `classify/class` |
| `tissue.csv` | One row per tissue region, with its scores in `score/ki67.cells`, `.unclassified`, `.positive`, `.positivity`, `.h_score` and `.allred` (with `--prefix` in place of `ki67`) |
| `ihc_pipeline.json` | The five stages and the exports as a pipeline file for `slideio-processor run` |

The columns of `tissue.csv` without `score/` (`ki67.cells` and so on) are empty. Positivity is a
fraction from 0 to 1 in the file.

The pixel parameters in the pipeline file follow from this slide's pixel size. Regenerate it for
slides scanned at another resolution, and pass `--pixel-size-um` to `slideio-processor run` when
this script printed `(override)`.

Console output of the first run looks like this (the numbers are illustrative). The two last
stages annotate objects and write none, so they report 0 objects written and the number they
annotated: the cells for `classify`, the tissue regions for `score`.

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
`score` run again.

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
| `--cutoffs`, `--compartment` | `classify`, `score` |
| `--prefix` | `score` |
| `--cell-radius-um` | `cells`, `classify`, `score` |
| a threshold option, `--nucleus-diameter-um` (when the derived pixel sizes change) | `nuclei`, `cells`, `classify`, `score` |
| `--roi`, `--pixel-size-um` | the stages whose parameters or input change |

Use a separate workspace for each slide and scene.

## 7. Troubleshooting

| Symptom | Likely cause | What to try |
|---|---|---|
| `no tissue found` | Unusually pale or unsaturated staining, or a wrong pixel size | Check `--pixel-size-um` and the region given with `--roi` |
| `cells: 0`, and the warning `the slide reports an implausible pixel size (... um)` | TIFF dpi default read as the pixel size | `--pixel-size-um 0.25` (or the real value) |
| Pale negative nuclei missed | Threshold too high, often because dark DAB nuclei raise it | A lower `--hematoxylin-threshold`, or `--threshold-method percentile` |
| Stroma or cytoplasm counted as nuclei | Threshold too low, or DAB outside the nuclei | A higher `--hematoxylin-threshold` |
| Large nuclei missing | Nuclei wider than 15 um are removed by the chain | No option here; see `--max-nucleus-size-um` of `nucleus_segmentation.py` |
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
| `--compartment` | `nucleus` | `nucleus`, `cytoplasm` or `cell`: where the DAB is read |
| `--cell-radius-um` | 3.0 | How far a cell reaches beyond its nucleus |
| `--prefix` | `ki67` | Prefix of the score columns |
| `--threshold-method` | `multi-otsu` | How the nucleus threshold is set; the methods are those of [nucleus_segmentation.py](nucleus_segmentation.md#5-choosing-the-threshold) |
| `--hematoxylin-threshold` | — | Fixed nucleus cut-off; here in the optical density of hematoxylin **plus DAB** |
| `--nucleus-diameter-um` | 3 | Smaller nucleus diameter |

The largest nucleus is fixed at 15 um, the default of `--max-nucleus-size-um` in
`nucleus_segmentation.py`. It caps the nucleus a cell may grow from: the nuclei stage removes
wider areas, and `segment.expand_cells` grows no cell from a wider nucleus.

`python examples/ihc_scoring.py --help` prints the same list.
