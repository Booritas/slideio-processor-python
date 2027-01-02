# slideio-processor

Python bindings for the C++ library slideio-processor: run a pipeline file against a slide
scene, from Python or from the command line.

## Install

```
pip install slideio-processor
```

The package pins `slideio==2.11.1` and uses that copy of SlideIO; install the `slideio`
version this package pins. Only one SlideIO is loaded per process.

## Python

```python
from slideio_processor import PipelineFile, SlideRun

pipeline = PipelineFile.load("pipeline.json")
result = SlideRun(pipeline, "slide.svs", "workspace", "out", slide_id="case-1").run(
    progress=lambda name, fraction, done, total: None)
for stage in result.stages:
    print(stage.name, stage.ran, stage.objects_written)
```

## Command line

```
slideio-processor run --pipeline <file> --slide <path> [--scene <index>] \
    --workspace <dir> --out <dir> [--slide-id <id>] \
    [--pixel-size-um <microns> | --slide-pixel-size] [--quiet]
```

`python -m slideio_processor` is equivalent. stdout gets one line per stage and per export;
stderr gets progress unless `--quiet`. Exit codes: 0 success, 1 a processing error
(`error: <ClassName>: <message>`), 2 usage error, 130 interrupted.

The slide id is the identifier the CSV and GeoJSON exports carry; the default is empty, which
means they carry none. Pass `--slide-id` to identify the slide there. Choose an id that is not
patient-identifying.

The level-0 pixel size, which scales the `.um` and `.um2` measurements, comes from the slide
when the slide records one. `--pixel-size-um 0.25` overrides it and stores the value in the
workspace, so later runs keep it; changing it makes every stage stale. `--slide-pixel-size`
clears a stored override. The two flags exclude each other. From Python, give
`pixel_size_um=` to `SlideRun`, `Workspace.create` and `Workspace.open`, and `slide_pixel_size=True`
to `SlideRun`; `Workspace.pixel_size_um` (None when neither the override nor the slide has a
value), `Workspace.pixel_size_overridden` and `Workspace.clear_pixel_size()` read and clear it.
A Python operation sees it as `TileContext.pixel_size_um`.

## Examples

Scripts in [`examples/`](examples) run on one slide scene and write GeoJSON, CSV and a
pipeline file for `slideio-processor run`; `--overlay` (with Pillow) draws the result.

- [`tissue_detection.py`](examples/tissue_detection.py): the tissue regions of a slide with
  the built-in `segment.tissue_detect` at a coarse pyramid level, for brightfield (RGB) and
  fluorescence (any channel count) slides; `--mode` picks one, by default from the channel
  count, so a 3-channel fluorescence slide needs `--mode fluorescence`.
  `--simplify-tolerance` (analysis-level pixels; 1 removes the pixel staircase) and
  `--min-hole-area-um2` shrink the outlines for a viewer and for later stages restricted to
  the tissue; the hole bound also drops every region smaller than it.
  `python tissue_detection.py slide.svs --workspace ws --out out --overlay`
- [`nucleus_segmentation.py`](examples/nucleus_segmentation.py): nuclei of an H&E or a
  fluorescence slide at full resolution, restricted to the tissue, from built-in operations
  only (stain deconvolution for H&E or the nuclear channel, DAPI or Hoechst, for fluorescence;
  threshold, hole filling, opening, removal of stained areas larger than a nucleus for H&E
  or than a clump of nuclei for fluorescence,
  distance transform, watershed). `--seeds blob` seeds the watershed from the maxima of a
  scale-normalised blob response instead (`pixel.blob_response`, `segment.local_maxima`) and
  cuts touching nuclei at the intensity valley between them, where each gets its own seed;
  `--seed-floor` suppresses weak maxima. The watershed comes with the blur and marker distance
  exposed for declumping (`--blur-sigma-px`, `--marker-distance-um`). `--mode` picks
  brightfield or fluorescence, by default from the channel count, as in `tissue_detection.py`;
  `--nuclear-channel` names the nuclear channel when it is not called DAPI or Hoechst. Try it
  on a region first:
  `python nucleus_segmentation.py slide.svs --workspace ws --out out
  --roi 2200,4500,1000,1000 --overlay`
  The manual, [`nucleus_segmentation.md`](examples/nucleus_segmentation.md), covers the
  threshold methods, the size options, the outputs and troubleshooting.
- [`ihc_scoring.py`](examples/ihc_scoring.py): scores an H-DAB (IHC) slide: nuclei, cells grown
  from them (by distance, or with `--cell-growth propagation` along the hematoxylin stain), a DAB
  class per cell, and positivity, H-score and Allred score per tissue region and for the slide.
  With `--membrane-width-um` it also measures a membrane band, which `--compartment membrane`
  grades, and records each cell's ring completeness.
  With `--tissue-distance` it attaches each cell to its tissue region and records its distance to
  the tissue edge.
  With `--neighbour-radius-um` it also counts, per cell, the cells (or with `--neighbour-class`
  the cells of one class) within that radius.
  With `--density` it also counts the cells in each square of the given side and writes that grid
  to `density.tif`.
  The default cut-offs need calibrating per marker, scanner and protocol.
  `python ihc_scoring.py slide.svs --workspace ws --out out --roi 2200,4500,1000,1000`
  The manual, [`ihc_scoring.md`](examples/ihc_scoring.md), covers the stages, the cut-offs, the
  outputs and troubleshooting.

Each script's docstring explains its parameters; `--help` lists them.

## Python operations

Subclass `Operation` to run your own code tile by tile inside a pipeline file. Defining the
class registers it, by `name`, for every `SlideRun` in the process.

```python
import numpy
from skimage.measure import label
from slideio_processor import Operation, Output, Parameter


class NucleiSegmenter(Operation):
    name = "myLab.nucleiSegmenter"
    version = "1.0"
    description = "Labels the bright regions of a tile."
    output = Output.LABELS          # or Output.RASTER
    halo = 32                       # level pixels of context on all four sides
    max_concurrency = 1             # e.g. one model on one GPU
    parameters = {
        "threshold": Parameter(0.5, description="Foreground above this fraction of 255.",
                               minimum=0.0, maximum=1.0),
    }

    def __init__(self, parameters):  # once per stage, on the first tile
        super().__init__(parameters)
        self.threshold = parameters["threshold"]

    def apply(self, tile, context):
        # tile: a C-contiguous copy, shape (height, width, planes), over the halo rect.
        # Return int32 labels of shape (height, width) over the same rect.
        mask = tile.mean(axis=2) > self.threshold * 255
        return label(mask).astype(numpy.int32)
```

In the pipeline file, a stage's parameters carry the class's `version`, so that changing the
version changes what the file declares. `NucleiSegmenter.stage_parameters(threshold=0.4)` builds
that dict: `{"version": "1.0", "threshold": 0.4}`. A run refuses a stage whose `version` is
missing or differs from the class's, before it creates the workspace.

The module that defines the class goes in the pipeline file's `requires` list, so that
`SlideRun.run` imports it (and so registers the class) before the run starts:

```python
pipeline = PipelineFile.from_json(text)   # or build one with PipelineFile()
pipeline.require("mylab.models")          # the module that defines NucleiSegmenter
```

- `Output.LABELS`: `apply` returns `int32` labels, `(H, W)` or `(H, W, 1)`; the library turns
  them into objects, joining those that cross tile borders. `Output.RASTER`: `apply` returns an
  array of `output_dtype` (default `float32`) and shape `(H, W, output_planes)`, or `(H, W)`
  for one plane. `H` and `W` are the halo rect's size. Arrays are checked, never cast.
- `context` is a `TileContext`: `tile_rect`, `halo_rect`, `level`, `level_scale`,
  `pixel_size_um` and `cancelled`.
- Put the modules that define operations in the file's `requires` list (`PipelineFile.require`).
  `SlideRun.run` imports them first, on the calling thread; a module whose import raises
  (`ImportError` or any other exception) gives an `InvalidArgumentError` naming it, chained to
  the original exception, before the workspace is touched. The command line adds nothing to
  `sys.path`: the modules must be installed or on `PYTHONPATH`.
- **Describing operations.** `catalog()` lists every operation as the library describes it,
  followed by the object rules, which `registered_rules()` names; `describe(name)` describes one
  operation or rule, such as `describe("object.score")`. The `parameters` member is a JSON
  Schema. A Python class contributes its `description` and, per parameter, what its `Parameter`
  declares; a value outside a declared range or not among the choices is refused before the run.
- **Labels and halo.** With `Output.LABELS`, an object that touches a halo edge inside the level
  is dropped and counted in `truncated_objects`. Set `halo` at least as large as the largest
  object.
- **Concurrency.** `max_concurrency` limits concurrent `apply` calls; `__init__` is not covered
  by it. Each `apply` call may run on a fresh Python thread state, so do not rely on
  `threading.local` across tiles.
- **Ctrl-C.** The run stops after the current `apply` or `__init__` returns; `context.cancelled`
  lets a long `apply` stop early.
- **Staleness.** A stage is stale when what the file declares differs from its record.
  Changing an operation's code without bumping `version` does not make the stage stale.
- **Failures.** When `__init__` or `apply` raises, `SlideRun.run` raises a `StageError` naming
  the operation (`operation_name`), with your exception as its `__cause__`. The cause is
  attached by operation name, so two runs of the same operation at once in one process may
  attach each other's exception, and a concurrent run's records may be cleared. When another
  tile of the same operation raised too, its exception may be attached instead. Run one slide
  per process.
- Redefining a class under a registered name replaces it, as when a notebook cell is re-run;
  a running stage keeps its class, and later stages of the same run use the class registered
  when they start. The replaced class stays alive: it is never released.

## Workspaces

A `Workspace` is a directory that binds one slide scene to a store. Build a pipeline in it
step by step, look at the results, export them, and save what you built as a pipeline file
for `SlideRun`:

```python
import slideio
from slideio_processor import (ExportSpec, PipelineFile, PipelineSpec, StageDefinition,
                               Workspace)

slide = slideio.open_slide("slide.png", "GDAL")   # the driver for the slide's format
with Workspace.create("workspace", slide.get_scene(0), scene=0) as ws:
    ws.declare_layer("nuclei")
    ws.declare_stage(StageDefinition(
        "nuclei",
        PipelineSpec()
        .add("pixel.colour_convert", **{"from": "Rgb", "to": "Grey"})
        .add("pixel.threshold_fixed", value=128.0, direction="Below")
        .add("segment.connected_components"),
        writes_layers=("nuclei",)))
    ws.run_stage("nuclei")

    print(ws.count(layer="nuclei"))
    table = ws.dataframe(layer="nuclei")             # needs pandas
    print(ws.summary(layer="nuclei", measurements=["area"]).measurements["area"].mean)

    ws.export([ExportSpec.csv("nuclei.csv", "nuclei"),
               ExportSpec.geojson("nuclei.geojson", "nuclei")], "out", slide_id="case-1")

    with open("pipeline.json", "w", encoding="utf-8") as f:
        f.write(PipelineFile.from_workspace(ws)
                .add_export(ExportSpec.csv("nuclei.csv", "nuclei")).to_json())
```

- **Slides.** `Workspace.create(path, slide)` takes a slide path (`scene=` defaults to 0) or an
  open `slideio.Scene`, with `scene=` then required: a `Scene` cannot tell its own index.
  SlideIO has no automatic driver; name the one for the format ("GDAL" for PNG and JPEG).
- **Transformed scenes.** A scene from `slideio.transform_scene` reports its origin's file
  path, so a workspace accepts it; reopening that workspace by path binds the untransformed
  slide.
- **Declarations.** Layers and rasters are named by `str`. Declaring one again with the same
  definition is accepted and changes nothing; another definition raises
  `InvalidArgumentError`. A raster has one writer: give each stage that writes one its own.
  `Workspace.open_read_only` takes no writer lock; it refuses every declare and drop.
- **Closing.** A closed workspace still answers `path`, `slide_path`, `scene_index`,
  `read_only` and `closed`; every other member raises `IoError`, and so does the next fetch of
  a result iterator that outlived it.
- **One long call at a time.** `run_stage` and `export` are the long calls: one runs per
  `Workspace` object at a time, and a second one, `close()`, `describe()`, or any declare, drop
  or `mark_stale` of the object raises `InvalidArgumentError` meanwhile. Queries may run alongside
  from other threads. Ctrl-C cancels a long call and raises `KeyboardInterrupt` once it has
  stopped (a second Ctrl-C does not cut the wait short); a `Cancellation` raises
  `CancelledError`. A cancellation that arrives during a stage's last operation may let the
  stage complete (a library limitation); a cancelled export leaves no file of that export;
  files of earlier specs in the same call stay.
- **Configuration and logging.** A `Configuration` (its `None` fields keep the library
  defaults) is passed to `Workspace.create`, `open`, `open_read_only` and `SlideRun`; logging is
  set once per process with `configure_logging`. `log_file` and `log_level` in a
  `Configuration` take effect only through `configure_logging`; a run or workspace given them
  does not reconfigure logging.

  ```python
  from slideio_processor import (Configuration, LogLevel, PipelineFile, SlideRun, Workspace,
                                 configure_logging)

  configure_logging(LogLevel.INFO, python=True)   # library messages to logging "slideio_processor"
  config = Configuration(worker_count=4, tile_size=(1024, 1024))
  ws = Workspace.create("workspace", "slide.svs", configuration=config)
  run = SlideRun(PipelineFile.load("pipeline.json"), "slide.svs", "run-workspace", "out",
                 configuration=config)
  ```
- **Summary.** `ws.describe()` returns the library's JSON summary (layers with counts and
  writer stages, rasters, stages with status, outcome, counters and record, vocabulary,
  measurement names) as a dict; it works on a read-only workspace and alongside a run by
  another process.
- **Statuses.** A stage is `StageStatus.CANCELLED` after a cancelled run, with
  `StageInfo.outcome == "cancelled"`; a failed stage's `outcome` is its error text. A token
  already cancelled when the run starts raises `CancelledError` and leaves the stage as it
  was, for any stage kind.
  `StageInfo.counters` holds the counts of the last completed run. It is `None` for a stage
  that never ran or is running, and `{}` after a failed or cancelled run.
- **Region of interest.** `Workspace.roi_from_geojson(path)` reads the first polygon of a
  GeoJSON file as the rings, in level-0 pixels, that `PipelineSpec` takes:
  `PipelineSpec(polygon=Workspace.roi_from_geojson("roi.geojson"))`.
- **Queries.** `count`, `objects` (records), `batches` (NumPy columns), `dataframe` and
  `summary` take an `ObjectQuery` or its fields as keywords. `at_least` and `at_most` name
  measurements without checking them: an unknown name matches nothing.
- **Measurement values only.** Records, batches and DataFrames carry measurement values as
  `float`, without units (the CSV export carries the units). A measurement an object lacks is
  `NaN` in batches and DataFrames and absent from a record.
- **Reading a raster.** `ws.read_raster(name, rect=None)` returns a `RasterBlock`: `samples`, a
  NumPy array `(rows, cols)`, or `(planes, rows, cols)` for several planes; `rect`, the area they
  cover; and `scale`, the level-0 pixels per sample. The `rect` argument is `(x, y, width, height)`
  in level-0 pixels relative to the scene (default: the whole scene), rounded outward to whole
  samples; samples outside the raster are 0. A raster written at level 0, such as a density grid,
  is returned exactly; one written at a coarser level may be resampled, nearest, within a pixel.
  A whole-scene read of a coarser raster often ends in a row or column of zeros, because the
  area is rounded outward to whole samples; the TIFF export counts samples the same way.
  A read that needs more than the configuration's `memory_ceiling_bytes` raises
  `InvalidArgumentError`, as does a raster no stage has written.
- **Exports.** `export` writes the same files a `SlideRun` with the same `ExportSpec` writes,
  and works on a read-only workspace. A label mask holds each object's label value; the
  built-in operations attach no labels, so their objects rasterise as 0.
- **Pipeline files.** `PipelineFile.from_workspace(ws)` takes the layers, rasters and stages
  (not the exports) and requires the module of each Python operation the stages use. An
  operation defined in `__main__` (a notebook or a script) is not required: move it to a module
  before running the file elsewhere.
- **Slide paths in logs and exports.** Log messages may carry slide and workspace paths, and
  exports carry whatever `slide_id` the caller passes (a path, if one is passed). A log file
  (`configure_logging(file=...)`), the Python log records and the export files therefore fall
  under the deployment's HIPAA Security Rule and GDPR controls for their storage and access.
  Choose a `slide_id` that is not patient-identifying. A pipeline file, a stage record,
  `describe()` and import error messages carry the import file's path as given. The
  `describe()` summary also carries `workspacePath`, `slide.path` and `provenance.slideId`,
  and a failed stage's `outcome` (also `StageInfo.outcome`) can carry the import path. An MCP
  server or other tool must redact or omit all of these before returning them to a user or to
  a language model; slide and annotation file names and slide ids often carry case identifiers.

### Importing objects

An import stage takes its objects from a file instead of running a pipeline: a GeoJSON
feature collection, QuPath-shaped, or a label mask. Its `pipeline` is `None`, it writes one
layer and, apart from `depends_on`, it declares nothing else.

```python
from slideio_processor import (ImportKind, ImportPolicy, PipelineFile, SlideRun,
                               StageDefinition, Workspace)

with Workspace.create("import-workspace", "slide.svs") as ws:
    ws.declare_layer("cells")
    ws.declare_layer("regions")
    ws.declare_stage(StageDefinition(
        "cells", None, writes_layers=("cells",),
        imports_file=(ImportKind.GEOJSON, "cells.geojson"),
        import_policy=ImportPolicy.PERMISSIVE))     # register labels the vocabulary lacks
    ws.declare_stage(StageDefinition(
        "regions", None, writes_layers=("regions",),
        imports_file=(ImportKind.LABEL_MASK, "regions.tif"),
        label_values={1: "Tumor", 2: "Stroma"}))
    for name in ("cells", "regions"):
        result = ws.run_stage(name)
        print(result.objects_imported, result.labels_registered, result.features_skipped)
    pipeline = PipelineFile.from_workspace(ws)

run = SlideRun(pipeline, "other.svs", "other-workspace", "other-out")
run.import_path("cells", "other-cells.geojson").import_path("regions", "other-regions.tif")
run.run()
```

Paths are recorded as given; a relative path resolves against the working directory of the
process that runs the stage.

- **The file.** Its path is part of the declaration, so another path is a changed stage. A file
  changed under the same path does not make the stage stale: to re-import it, call
  `run_stage()` again, or `Workspace.mark_stale()` before a `SlideRun`.
- **Failed imports.** The file is opened only when the stage runs, and is checked before the
  run touches the stage. A file that is missing, cannot be opened or parsed (malformed
  GeoJSON), a label `STRICT` refuses, or a label mask of the wrong type, channels or size,
  raises `StageError` before anything changes, so a re-run keeps the earlier objects and the
  status. A cancellation at that point raises `CancelledError` with nothing changed. A failure
  after that (a file changed between the check and the import, unreadable mask pixels) leaves
  the stage `FAILED` with no objects.
- **Labels.** `import_policy` says what happens to a label the vocabulary lacks:
  `ImportPolicy.STRICT`, the default, refuses the run on a label the vocabulary lacks, and
  `PERMISSIVE` registers it.
  `label_values` maps the pixel values of a label mask to labels, and is not accepted for
  GeoJSON. Objects of other values stay unlabelled. An `ObjectQuery`'s `label` finds the
  labelled ones, whose `ObjectRecord.label` stays `None`.
- **Label masks.** In the mask, 0 is background and each connected region of one other value
  becomes an object. The image's size must match a pyramid level of the slide exactly. SlideIO
  must open it as a single-channel integer raster of at most 32 bits. A greyscale TIFF written
  by Pillow with its defaults, which carries no `SamplesPerPixel` tag, is read as one channel
  (SlideIO wheels published from 2026-12-27 on; older wheels need the tag,
  `tiffinfo={277: 1}`).
- **Counts.** `objects_imported` counts the objects the file gave and `labels_registered` the
  labels a permissive import added. `features_skipped` counts the GeoJSON features without a
  supported geometry or, for a label mask, the truncated objects. `SlideRun`'s `StageResult`
  reports `objects_imported`, `labels_registered` and `features_skipped`.
- **Other slides.** `PipelineFile.from_workspace` keeps the path the workspace records.
  `SlideRun.import_path(stage, path)` replaces it. The override persists for the life of the
  `SlideRun` object and cannot be removed; another call for the same stage replaces the path.
  A stage name the file lacks, or one that imports no file, makes `run()` raise `StageError`.

### Refining objects

`segment.refine_objects` revisits the objects of an earlier stage, one at a time, and splits,
replaces or removes the ones a query selects. The raw objects must be in a **primitive**
layer (`declare_primitive_layer`), since every refined object records a derived-from edge to
the raw object it came from; the refined objects go to a new layer.

```python
from slideio_processor import (LayerRasterContent, ObjectQuery, PipelineSpec, RefineAction,
                               StageDefinition)

anchor = LayerRasterContent.OBJECT_ANCHOR
split = RefineAction("clumps", operations=[
    ("pixel.distance_weight", {"maximumDistancePx": 20}),
    ("segment.watershed", {"minimumMarkerDistancePx": 6, "maximumMarkerSpacingPx": 40})],
    maximum_neck_ratio=0.85)
ws.declare_stage(StageDefinition(
    "refined",
    PipelineSpec()
    .add("pixel.colour_convert", **{"from": "Rgb", "to": "Grey"})
    .add("pixel.threshold_fixed", value=128.0, direction="Below")
    .add("segment.refine_objects", auxiliaryName="all", maximumObjectSizePx=64,
         actions=[RefineAction("junk"), split]),
    reads_layers_as_raster={
        "all": ("raw", anchor),
        "junk": (ObjectQuery(layer="raw", at_most={"area": 40.0}), anchor),
        "clumps": (ObjectQuery(layer="raw", at_least={"area": 650.0}), anchor)},
    restrict_to_layer="raw", writes_layers=("refined",)))
result = ws.run_stage("refined")
print(result.removed_objects, result.kept_whole_objects, result.oversize_objects, result.merged_objects)
```

- **Selections.** An entry of `reads_layers_as_raster` takes an `ObjectQuery` in place of a
  layer name; its `layer` must be set, and `limit` and `include_in_flight` are refused. The
  binding then holds only the selected objects. `auxiliaryName` names the unfiltered binding
  of every raw object.
- **Actions.** Each `RefineAction` names a selection binding (`select`) and a chain of catalog
  operations ending in a segmenter, run on the object's own pixels; what it segments
  replaces the object, and no operations removes it. The first action whose selection names
  an object applies; an object no action selects passes through unchanged. Pieces smaller
  than `minimum_piece_area_px` are absorbed into a neighbour; `maximum_neck_ratio` keeps an
  object whole unless it is that much narrower at the cut than its narrowest piece. Pass the
  actions as a list to `PipelineSpec.add(..., actions=[...])`; an empty list, or leaving
  `actions` out, means none. Python operations cannot be part of a chain.
- **Merging.** With `merge_distance_px` set, the objects an action owns that lie within that
  distance of each other (the Manhattan gap in analysis-level pixels; 0 merges touching
  objects) become one object before its chain runs. `minimum_bridge_intensity_fraction` above
  0 also asks the first plane along the straight path between two objects to be at least that
  fraction of the neighbouring object pixels, and needs a distance of at least 1. Touching
  objects have no path between them, so they merge at every fraction. An action
  with a distance and no operations keeps each merged group whole instead of removing it.
  `merged_objects` counts the objects merging took away.
- **Measurements to select on.** `PlaneMean` (a measurement kind a segmenter records when
  `measurements` names it) stores `plane.<i>.mean`, the mean of each input plane under the
  object, so a raw stage can record what a later selection bounds.
- **Counts.** `StageRunResult` and `SlideRun`'s `StageResult` report `removed_objects`,
  `kept_whole_objects` (split refused, or pieces absorbed into one), `oversize_objects`
  (larger than `maximumObjectSizePx`; `oversizeObjects` keeps, drops or fails on them),
  `merged_objects` (taken away by merging) and
  `dropped_pixels` (`segment.watershed` with `unreachedForeground="Drop"`).
- **Pipeline files.** A query is stored with the stage, so `PipelineFile.from_workspace` and
  `SlideRun` select the same objects on another run. `SlideRun` declares every stage of the
  file before it runs any, so a `label` filter resolves only against a workspace whose
  vocabulary already holds the label (on a fresh workspace it refuses the run, even when an
  earlier stage of the file adds the label), and a `stage` filter must name a stage that comes
  earlier in the file. `intersecting` and `within` are pixel coordinates of the slide the
  file was made on.
- **Python operations.** `RefineAction` and `PipelineSpec.add` refuse a Python operation in an
  action's chain when it is registered in the process at that time; a pipeline file loaded
  elsewhere is not checked, so keep chains to catalog operations.

### Object stages

An object stage reads no pixels: it selects objects the workspace holds and runs a rule over
them. It writes no pixels either, except that a rule which writes a raster, such as
`object.density`, writes the raster the stage's `writes_raster` names. `selects_objects` is an
`ObjectQuery` whose `layer` must be set (`limit` and `include_in_flight` are refused), and
`object_rule` is an `ObjectRule`. Such a stage has no pipeline and no `imports_file`.

```python
from slideio_processor import ObjectQuery, ObjectRule, StageDefinition

ws.declare_stage(StageDefinition(
    "classify",
    selects_objects=ObjectQuery(layer="nuclei"),
    object_rule=ObjectRule.threshold_classes("area", [200, 600, 1200],
                                              ["tiny", "small", "medium", "large"])))
ws.run_stage("classify")

ws.declare_stage(StageDefinition(
    "score", selects_objects=ObjectQuery(layer="regions"),
    reads_layers=("nuclei",), depends_on=("classify",),
    object_rule=ObjectRule.score("nuclei", "classify", 4, "nuclei_score")))
result = ws.run_stage("score")
print(result.objects_annotated, result.objects_skipped)
```

- **Rules.** `ObjectRule.threshold_classes` (`object.threshold_classes`) labels each object
  with the class its measurement falls in: class `i` below `cutoffs[i]`, else the last one.
  `ObjectRule.score` (`object.score`) counts the classified objects of a layer in each
  selected region (the stage must name that layer in `reads_layers`) and asserts
  `<prefix>.cells`, `.unclassified`, `.positive`, `.positivity`, `.h_score` and `.allred`
  on it. Its `bins` is 2 or 4 and equals the number of classes the `classes` stage produces.
  That stage must be listed in `depends_on`; the rule refuses the stage otherwise.
  `ObjectRule.neighbours` (`object.neighbours`) records, per selected object, the objects of a
  layer within `radius_px` of its outline: `<prefix>.count` and `.touching`, and, when the count
  is above 0, `.distance` and `.centroidDistance` to the nearest, with `.um` twins when the pixel
  size is known. `label` with `labelled_by` keeps only one class of a `threshold_classes` stage,
  which `depends_on` must list. A pool `layer` other than the selected one must be in
  `reads_layers`.
  `ObjectRule.relate` (`object.relate`) records `<prefix>.inside` per selected object and, when a
  region of the layer `regions` is found, the signed `.distance` and `.centroidDistance` to its
  boundary, positive inside, with `.um` twins when the pixel size is known. The region is the one
  that holds the object, else the nearest. An object inside a region gets it as its parent unless
  it has one or `assign_parent` is False. The regions layer must be in `reads_layers` and, to be a
  parent, an ancestor of the selected layer. `ObjectQuery.attachment` selects objects with or
  without a parent (`AttachmentFilter`).
  `ObjectRule.overlap` (`object.overlap`) compares each selected object with the objects of
  `layer`, such as annotations or another method's segmentation, by the level-0 pixels whose
  centre lies inside their outlines. Per selected object with an outline it records
  `<prefix>.count`, the objects that share a pixel with it; `.iou`, the intersection over union
  with the best match, the object with the greatest one (ties to the smaller id); `.fraction`,
  the share of the object that the best match holds; and `.covered`, the share that all of them
  hold together. Below `minimum_iou`, `.iou` and `.fraction` are 0 and the best match becomes no
  parent; `.count` and `.covered` do not depend on it. `label` alone keeps the objects of
  `layer` whose own label it is; with `labelled_by`, which needs `label`, those that a
  `threshold_classes` stage, which `depends_on` must list, put in that class. The layer must be
  in `reads_layers` and not be the selected one. With `assign_parent` (off by default) the best
  match becomes the parent of an object that has none, and the layer must be an ancestor of the
  selected one. `Workspace.summarise` summarises the figures.
  `ObjectRule.density` (`object.density`) bins the selected objects by anchor point into square
  cells, sized by `cell_size_um` or `cell_size_px` (one of the two; micrometres need the pixel
  size), and writes per cell the `count`, the `density` per mm² (needs the pixel size), or the
  `sum` or `mean` of `measurement` to the stage's `writes_raster`, a `float64` raster of one
  plane. With `asserted_by` the measurement is the one that stage, listed in `depends_on`,
  asserted; without it, the object's producer's. Empty cells hold 0, or NaN for `mean`.
  `ObjectRule(name, parameters)` spells any rule that `registered_rules()` lists; an unknown
  name fails when the stage runs.
- **Dependencies.** A stage depends on the stages that write its selection's layer. Name a
  stage whose labels or measurements the rule or the selection reads in `depends_on`, or a
  re-run of it may not make this stage stale.
- **Counts.** `StageRunResult` and `SlideRun`'s `StageResult` report `objects_annotated` and
  `objects_skipped`.
- **Anchors.** `SpatialPredicate.ANCHOR_INSIDE` admits an object whose anchor pixel lies
  inside the query's polygon, so each object is counted in one of two adjacent regions.
- **Pipeline files.** `SlideRun` declares every stage before it runs any, so on a new
  workspace a selection cannot filter on a label that an earlier stage of the file adds.

### Summaries and scores

`summarise` computes statistics of the objects a query selects inside the library, in groups,
and returns them as a dict. `score_summary` turns the classes a stage asserted into
positivity, H-score and Allred figures over any selection.

```python
classify = ObjectRule.threshold_classes("area", [2000, 4000, 6000],
                                        ["negative", "weak", "moderate", "strong"])
ws.declare_stage(StageDefinition(
    "classify", selects_objects=ObjectQuery(layer="nuclei"), object_rule=classify))
ws.run_stage("classify")

summary = ws.summarise(layer="nuclei", measurement="area", statistics=("count", "mean"),
                       percentiles=(50,), group_by=("labels_of", "classify"))
for group in summary["groups"]:
    print(group["key"], group["count"], group.get("mean"))

scores = ws.score_summary(layer="nuclei", classes="classify", bins=4)
print(scores["cells"], scores.get("positivity"), scores.get("hScore"), scores.get("allred"))
```

- **Arguments.** The selection is an `ObjectQuery` or its fields as keywords; `limit` is
  refused. `statistics` names `count`, `sum`, `mean`, `std_dev`, `min`, `max`, `density` and
  `area_fraction`; the count is always computed. `percentiles` (0 to 100) and `bins` (2 to 1024
  ascending histogram edges) add those two statistics. Everything that reads values needs
  `measurement`.
- **Groups.** `group_by` is `None`, `"label"` (the producing stage's label),
  `("labels_of", stage)`, `"parent"` or `("regions_of", layer)`. With `"regions_of"` an object
  belongs to the regions that hold its anchor pixel, and `regions` (an `ObjectQuery`) narrows
  which objects of the layer are regions; it may not set `include_in_flight`, because the
  selection's visibility applies to the regions too. `include_ungrouped=False` leaves out
  the objects in no group. An object contributes its whole area to its region, so `area_fraction` can
  exceed 1 under `"regions_of"`.
- **The dict.** The library's JSON: `measurement`, `assertedBy`, `groupBy`, `statistics`,
  `areaUnit` and `densityUnit` (when the workspace has a pixel size) and `groups`. A group has
  `key` (`None`, `{"label": name}` or `{"object": {"layer": name, "anchor": [x, y]}}`),
  `count`, `measured` and, as asked for, `sum`, `mean`, `stdDev`, `min`, `max`,
  `percentiles` (`[{"p", "value"}]`), `histogram` (`edges`, `counts`, `below`, `above`),
  `areaSquareMicrometres`, `densityPerSquareMillimetre` and `areaFraction`. A figure that is
  undefined is left out. With `group_by=("regions_of", "regions")` and
  `statistics=("count", "density")` the dict is:

  ```python
  {"groupBy": "RegionsOf", "statistics": ["Count", "Density"],
   "areaUnit": "um2", "densityUnit": "per_mm2",
   "groups": [{"key": {"object": {"layer": "regions", "anchor": [0, 0]}},
               "count": 1, "measured": 0, "areaSquareMicrometres": 40000.0,
               "densityPerSquareMillimetre": 25.0}]}
  ```

  A `measurement` name that no object carries is not an error: `measured` is 0, `sum` is 0, a
  histogram asked for has zero counts, and there is no mean, deviation, extreme or percentile.
- **Asserted values.** `asserted_by=stage` reads the measurement as that stage asserted it,
  such as `class` of a classifier or `<prefix>.h_score` of a score stage, which records and
  DataFrames do not carry.
- **Scores.** `score_summary(..., classes=stage, bins=2 or 4)` counts the selected cells by
  the `class_measurement` (default `"class"`) the stage asserted; bins from `positive_from` up
  are positive. A `bins` or `class_measurement` that a `threshold_classes` classifier does not
  produce is refused. It returns `bins`, `positiveFrom`, `minimumCells`, `cells`,
  `unclassified`, `counts`, `positive`, `classifier` and `classMeasurement` (the stage and
  measurement read) and, when there is a classified cell, `positivity`, `hScore` and `allred`
  (the last two with four bins only). Before the stage has completed, every cell is
  unclassified.
- **Integrated intensity.** The measurement kind `IntensityIntegrated`, which a segmenter or
  `measure.intensity` records only when `measurements` names it, is the sum of the samples
  over the object's level-0 pixel area. Its names are:
  - `intensity.<c>.integrated`, where `c` is the input plane index in the chain;
  - `plane.<i>.integrated`, for each input plane `i`, only when `PlaneMean` is named as well;
  - `<compartment>.plane.<i>.integrated`, from `segment.expand_cells`.
- **Texture.** `measure.texture` measures texture under the objects of another layer. The stage
  binds that layer with `reads_layers_as_raster={"objects": (layer,
  LayerRasterContent.OBJECT_ANCHOR)}`, where the key is whatever the operation's `objects` parameter
  names, and lists it in `annotates_layers=(layer,)`. The figures are
  `texture.<p>.haralick.<d>.<stat>` (thirteen Haralick statistics per offset distance in
  `distancesPx`, the four directions averaged), `texture.<p>.lbp.<0..9>` (the rotation-invariant
  uniform pattern histogram), `texture.<p>.entropy` and `texture.<p>.localStdDev` (window
  `windowPx`), each after the `prefix`. Grey levels (`levels`, default 8) are quantised per object
  over its own range unless `rangeMin` and `rangeMax` are given. `features` selects the families.
  `maximumObjectSizePx` (default 256, in pixels of the analysis level) must cover the largest
  object; a larger one is skipped and counted as truncated, though not every larger one is
  recognised. The figures are asserted on the existing objects, so read them with
  `asserted_by=<stage>` (see "Asserted values" above). The library's `docs/algorithms/texture.md`
  has the formulas and limits.
- **Texture planes.** `pixel.texture` turns one grey plane into planes of texture figures, one
  value at every pixel of the analysis level, and needs no objects. The stage names a raster in
  `writes_raster`, declared with as many planes as `features` selects, as in
  `ws.declare_raster("texture", "float32", planes=6)` for the default (a `float64` input gives
  `float64` planes). The default `features` are
  `haralick.contrast,haralick.inverseDifferenceMoment,haralick.angularSecondMoment,haralick.entropy,entropy,localStdDev`.
  The planes come in the library's canonical order, not the order of the words, so the default six
  are angular second moment, contrast, inverse difference moment, Haralick entropy, entropy and
  local standard deviation. The words `haralick` (13 statistics per distance in `distancesPx`) and
  `lbp` (10 bins) select whole families; `haralick,lbp,entropy,localStdDev` gives all 13·D + 12
  planes for D distances. The window is `windowPx` (default 15, odd) and clips at the level edge.
  Grey levels (`levels`, default 8) are quantised over `rangeMin`..`rangeMax`. Integer inputs up to
  32 bits default to their type range (`Int64` and `UInt64` are not supported) and float input
  must give both, so a stage after `pixel.colour_convert` (which writes `float32`) sets
  `rangeMin=0, rangeMax=255`. The library's `docs/algorithms/texture-planes.md` has the formulas,
  plane order and limits.
