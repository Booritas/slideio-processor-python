# Density rasters in the Python bindings — design

Date 2027-01-01. The bindings follow-up of the library's density-rasters design
(`slideio-processor/docs/superpowers/specs/2027-01-01-density-rasters-design.md`, §11) and of
the two follow-ups it produced (SlideRun's raster check; a pipeline file's one writer per
raster). Roadmap 2.4, bindings part.

## 1. Intent

An agent or a script declares a density stage over a layer of objects, runs it, and reads the
grid back as a numpy array, without leaving Python. Today the bindings pin a library without
`object.density`, accept `writes_raster` on an object stage without exercising it, and read a
raster only by exporting a TIFF and reopening it with slideio.

## 2. Goals

- The package builds against library main 45a4a81 (density rasters, SlideRun's raster check,
  the pipeline file's one-writer rule), with the submodule moved there.
- `ObjectRule.density(...)` builds `object.density` the way `score` and `relate` build theirs.
- An object stage with `writes_raster` declares, runs and populates its raster; the stage's
  record in `describe()` carries `writesRaster` (it already does: the record is stored whole).
- `Workspace.read_raster(name, *, rect=None)` returns a populated raster on its own sample
  grid as numpy, with the rectangle and scale it covers, refusing an array above the
  configuration's memory ceiling.
- The IHC example gains `--density` (a cell size in µm, default off) that declares a density
  stage over the cells and exports `density.tif` through the existing raster export.
- `PipelineFile.from_workspace`'s docstring mentions the refusal of two stages writing one
  raster and the way out.

## 3. Non-goals and anti-goals

- No raster write from Python; no pyramid levels or resampling on read: the raster's own grid
  only (the export covers a resampled TIFF).
- No change to the library. Everything it needs is public: `RasterRegistry::writtenScale`,
  `sourceFor`, `TileRasterSource::fillTile`.
- Anti-goal: a read-back that silently allocates gigabytes for a whole-slide raster at pixel
  scale; the ceiling refusal exists for that.

## 4. Constraints

- Build and tests as the package does today: conda env `processor`, wheel rebuilt with
  `SLIDEIO_INSTALL_DIR` pointing at the library's install; pytest from the scratchpad runner.
- CI: Windows, manylinux, macOS arm64 (`build.yml`).
- `scripts/check_pins.py` ties the slideio pin to the nested submodule; the library's nested
  SlideIO pin does not change in this move, so the check keeps passing (the builder confirms).
- One build or test run at a time on the host.

## 5. Approaches

Read-back, two shapes considered in the conversation: (a) `Workspace.read_raster` on the
raster's own grid with a ceiling refusal, chosen; (b) export only, rejected: an agent would
write and reopen a file for every look, and density grids are tiny. Everything else has one
sensible shape: the factory follows the existing ones; the example uses the existing export.

## 6. The parts

### 6.1 The pin

`extern/slideio-processor` moves to library main 45a4a81 (from d14201e's d726c83; the working
tree currently has an older checkout, which this supersedes). `README.md`'s pin note, if any,
follows. The library's public interface changed (new pure virtuals the bindings do not
subclass): a rebuild, nothing else.

### 6.2 `ObjectRule.density`

```python
@staticmethod
def density(*, cell_size_um=0.0, cell_size_px=0, statistic="count", measurement="",
            asserted_by="") -> "ObjectRule":
    """object.density: bins the selected objects by anchor point into square cells of
    cell_size_um (or cell_size_px, one of the two) and writes, to the stage's writes_raster
    (Float64, 1 plane), per cell: "count" of objects, "density" per mm², or the "sum" or
    "mean" of measurement (asserted by the stage asserted_by, which depends_on must list,
    or by the objects' producer when asserted_by is ""). Empty cells hold 0 (NaN for "mean").
    The grid starts at the scene origin; the last row and column may be partial cells."""
```

Parameters map to `cellSizeUm` (float), `cellSizePx` (int), `statistic` (one of `count`,
`density`, `sum`, `mean`, sent capitalised as the catalog's enum: `Count`, `Density`, `Sum`,
`Mean`; any other text refused in Python naming the choices), `measurement`, `assertedBy`. Both
cell sizes given, or neither, is left to the library (refused at create or at the run's gate
as the library rules). The factory itself refuses only a negative cell size or a non-number,
with its own checks: `_rule_real` refuses 0 and `_rule_int` accepts negatives, and 0 is the
library's "not given", so neither helper fits as it stands (my call, from the builder check).

### 6.3 An object stage with `writes_raster`

No change to `StageDefinition`. Tests: a density stage over the nuclei fixture declares, runs,
and leaves the raster populated (`ws.rasters()` shows it); the stage record in `describe()`
holds `"writesRaster": "<name>"`; a density stage whose `writes_raster` is missing is refused
by the run's gate with the library's message (the bindings surface the text).

### 6.4 `Workspace.read_raster`

```python
@dataclasses.dataclass(frozen=True)
class RasterBlock:
    """A raster read on its own sample grid: samples is (rows, cols) for one plane, else
    (planes, rows, cols), dtype the raster's; rect is (x, y, width, height) in level-0 pixels,
    the area the samples cover; scale is the pixels per sample along x and y."""
    samples: numpy.ndarray
    rect: Tuple[int, int, int, int]
    scale: float

def read_raster(self, name, *, rect=None) -> RasterBlock:
```

- `name` resolves as `rasters()` names do; an unknown raster raises `InvalidArgumentError`
  naming it; an unpopulated one raises `InvalidArgumentError` ("the raster 'r' has not been
  written").
- `rect` is `(x, y, width, height)` in level-0 pixels **relative to the scene's origin**, as
  objects and raster tiles are (the library's `RuleContext::sceneRect()` ruling, commit
  5b02f0b); the default is `(0, 0, width, height)` of the scene, never `getRect()`'s x and y,
  which place the scene within the slide. A test uses a scene with a non-zero origin.
- The samples are **nearest-sampled at `scale` level-0 pixels per sample** through the
  library's source, which samples the coarsest page no coarser than the view at the view's
  pixel centres with its own x and y scales. For a density grid (integer cell side, written at
  level 0) and for a raster written at level 0 that is exactly the stored samples; for a raster
  a tile stage wrote at a coarser level, whose stored scale can be fractional (a tile's
  rounded level-0 width over its pixel width) and can differ along y, it is a nearest
  resampling within a pixel of them (my call, from the builder check: exact samples for every
  raster would need the library to expose the y scale or the page size; refusing fractional
  scales would make most coarse rasters unreadable). The docstring says so.
- Rounding: by grid index. With `s = scale`, `c0 = gridFloor(x / s)` and
  `c1 = gridCeil((x + width) / s)` are the first cell and the one past the last; `cols = c1 - c0`,
  `x0 = gridFloor(c0 * s)`, `x1 = gridCeil(c1 * s)` (whole pixels), and the same for y and `rows`.
  The returned `rect` is `(x0, y0, x1 - x0, y1 - y0)`. The count is not taken from `x1 - x0`, whose
  rounding to whole pixels can add a cell at a fractional scale (600 pixels at 2.3: 261 cells, not
  262). `gridFloor` and `gridCeil` give the nearest integer when the value is within a relative
  1e-9 of it, else the floor or the ceiling: the stored scale is a quotient of integers, so
  `W / (W / n)` can land just above `n`, and `n * (W / n)` just above `W`. Samples outside the
  raster's extent read 0, as the library's source does.
- The native call refuses before allocating when `rows * cols * planes * itemsize` exceeds
  the configuration's `memory_ceiling_bytes` (`Workspace::configuration()`; the message names
  the bytes needed and the ceiling), as `InvalidArgumentError`.
- The native side builds one `BlockView` of `cols × rows` over the rounded rectangle at level
  0 with `planes` planes of the raster's type over a numpy array it owns, and calls
  `sourceFor(id)->fillTile(view)` with the GIL released.
- `scale` is `RasterRegistry::writtenScale(id)`.

### 6.5 The IHC example

`--density UM` (optional): after scoring, declares stage `density` with
`selects_objects=ObjectQuery(layer=CELLS)`, `ObjectRule.density(cell_size_um=UM)`,
`writes_raster="density"` (declared Float64, 1 plane), and adds a `rasterTiff` export
`density.tif`; the example's markdown gains a paragraph. `--density` left out changes nothing.

### 6.6 Documentation

`README.md`: the object-stages passage gains the density rule; the "No raster read-back"
bullet becomes the read-back's description; the rasters bullet mentions the one writer per
raster. `PipelineFile.from_workspace` docstring: the refusal and the way out (redeclare one
stage with another raster, or none when its rule or pipeline writes none). Traceability as the
package keeps it.

## 7. Left to the builder

The ceiling comes from the library's `Workspace::configuration().memoryCeilingBytes()`; whether `RasterBlock` lives in `workspace.py` or `objects.py`; the
scene rectangle's source on the native side (`scene()->getRect()` as the summary reads it);
the tests' cell sizes.

## As built

- **Counting by grid index.** `read_raster` counts samples by grid index and snaps a quotient
  within a relative 1e-9 of an integer to it, as §6.4 now says, because the stored scale is a
  quotient of integers. No test fixture has a pyramid, so at fractional scales only the
  arithmetic is tested, through the private `_grid_span` helper.
- **`RasterBlock`.** It is declared with `eq=False` as well as frozen. A generated `==` would
  compare the sample arrays and raise.
- **Huge rectangles.** A rounded rectangle with a corner beyond 2^53 is refused as "out of
  range". The conversion to a 64-bit integer would otherwise be undefined.
- **The scene's size.** The native module calls `slideio::Scene::getRect()` directly for the
  width and height. It already linked SlideIO through the engine.
