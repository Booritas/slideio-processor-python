"""Tissue detection on a whole-slide image with slideio-processor.

Finds the tissue regions of one slide scene with the built-in operation
segment.tissue_detect, at a coarse pyramid level, and writes:

  <out>/tissue.geojson   the tissue regions as polygons (level-0 pixel coordinates)
  <out>/tissue.csv       one row per region: area and perimeter (and micrometre values
                         when the slide reports its pixel size)
  <out>/tissue_pipeline.json
                         the same stage as a pipeline file, to run on other slides with
                         `slideio-processor run --pipeline ... --slide ...`
                         (the pixel size is not in the file: if this script printed
                         `pixel size: <v> um (override)`, add `--pixel-size-um <v>`)
  <out>/tissue_overlay.png
                         (with --overlay, needs Pillow) the regions drawn over a
                         thumbnail of the scene

segment.tissue_detect has two modes; choose one with --mode, which by default follows
the channel count. Brightfield (the default for 3-channel scenes) marks a pixel as tissue
when its colour is saturated enough
((max(R,G,B) - min(R,G,B)) / max(R,G,B) > --saturation). Fluorescence (the default for
any other channel count) marks a pixel as tissue when the maximum over all channels
exceeds a cut-off: by default the triangle cut-off of the whole-slide histogram, or a
fixed one with --intensity-threshold (in the scene's pixel units). A 3-channel
fluorescence slide needs --mode fluorescence, since 3 channels default to brightfield.
The triangle cut-off needs 8- or 16-bit pixels, so a Float32 scene needs
--intensity-threshold. Either way it closes small gaps with a disc of --closing-radius
pixels at the analysis level, and returns each connected region as an object with `area`
and `perimeter` in level-0 pixels.

The outlines are traced along pixel edges, a staircase with one-pixel steps at the
analysis level, and every speck of glass inside the tissue is a hole. Two options shrink
them, which keeps the GeoJSON small for a viewer and makes later stages restricted to the
tissue cheaper; both are off by default:

  --simplify-tolerance   simplifies every outline with a topology-preserving
                         Douglas-Peucker to this tolerance, in analysis-level pixels
                         (0 to 64); 1 removes the staircase. Each region keeps its id and
                         stays a valid polygon; area and perimeter describe the simplified
                         outline. Neighbouring regions may overlap by up to the tolerance.
  --min-hole-area-um2    removes holes smaller than this, in square micrometres. It is
                         also a minimum region area: every region smaller than it is
                         dropped as well, which removes the islands of tissue that sat in
                         the removed holes. Needs the slide's pixel size.

Example:
    python tissue_detection.py slide.svs --workspace ws --out out --overlay
    python tissue_detection.py fluorescence.qptiff --workspace ws --out out --overlay

Slide paths and the slide id end up in logs and export files; keep them in storage
covered by the deployment's HIPAA Security Rule and GDPR controls, and choose a
--slide-id that is not patient-identifying.
"""

import argparse
import math
import os
import sys

import slideio
from slideio_processor import (ExportSpec, PipelineFile, PipelineSpec, StageDefinition,
                               Workspace)

# SlideIO has no automatic driver: pick one from the file name.
_DRIVERS = [
    (".ome.tiff", "OMETIFF"), (".ome.tif", "OMETIFF"),
    (".svs", "SVS"), (".afi", "AFI"), (".scn", "SCN"), (".czi", "CZI"), (".zvi", "ZVI"),
    (".dcm", "DCM"), (".ndpi", "NDPI"), (".vsi", "VSI"), (".qptiff", "QPTIFF"),
    (".tif", "GDAL"), (".tiff", "GDAL"), (".png", "GDAL"), (".jpg", "GDAL"), (".jpeg", "GDAL"),
]

LAYER = "tissue"
STAGE = "tissue"


def driver_for(path):
    lower = path.lower()
    for suffix, driver in _DRIVERS:
        if lower.endswith(suffix):
            return driver
    raise SystemExit(f"cannot tell the SlideIO driver of {path!r}; pass --driver")


def choose_level(scene, target_downsample):
    """The finest pyramid level whose downsample is at least target_downsample, or the
    coarsest level when none is. Tissue detection needs no cellular detail, and a coarse
    level runs in seconds instead of minutes."""
    chosen = 0
    for index in range(scene.num_zoom_levels):
        info = scene.get_zoom_level_info(index)
        chosen = index
        if 1.0 / info.scale >= target_downsample:
            break
    return chosen


# A level-0 microscopy pixel is well below this. A plain TIFF without a real pixel size often
# carries the 72 or 96 dpi default, which reads as 353 or 265 um.
MAX_PIXEL_UM = 20.0


def pixel_size_um(scene):
    """The level-0 pixel width in micrometres, or None when the slide does not report a
    plausible one."""
    width_um = scene.resolution[0] * 1e6
    return width_um if 0 < width_um <= MAX_PIXEL_UM else None


# Twin of the own-size expression in nucleus_segmentation.py workspace_pixel_size: keep in step.
def slide_own_pixel_um(scene):
    """The pixel size the slide reports for the workspace: the level-0 width in micrometres
    when x and y agree and it is above 0, else 0."""
    x, y = scene.resolution[0] * 1e6, scene.resolution[1] * 1e6
    return x if x > 0 and math.isclose(x, y, rel_tol=1e-6) else 0.0


# Twin of workspace_pixel_size in nucleus_segmentation.py: keep them in step.
def workspace_pixel_size(scene, pixel_um):
    """pixel_um when it differs from the pixel size the slide itself reports, else None: the
    value to pass to Workspace as pixel_size_um, so its exports use the size used here. The
    slide's own value is slide_own_pixel_um."""
    if pixel_um is None:
        return None
    own = slide_own_pixel_um(scene)
    return None if math.isclose(pixel_um, own, rel_tol=1e-9) else pixel_um


def tissue_stage(level, mode, saturation, intensity_threshold, closing_radius, minimum_area_px,
                 simplify_tolerance=0.0, minimum_hole_area_px=0):
    parameters = {"closingRadiusPx": closing_radius,         # analysis-level pixels
                  "minimumRegionAreaPx": minimum_area_px}    # square level-0 pixels
    # Passed only when set, so a stage without them is the same stage as before they existed.
    if simplify_tolerance > 0:
        parameters["simplifyTolerancePx"] = simplify_tolerance   # analysis-level pixels
    if minimum_hole_area_px > 0:
        parameters["minimumHoleAreaPx"] = minimum_hole_area_px   # square level-0 pixels
    if mode == "fluorescence":
        parameters["mode"] = "Fluorescence"
        if intensity_threshold is not None:
            parameters["thresholdMethod"] = "Fixed"
            parameters["intensityThreshold"] = intensity_threshold
        # else: the default Triangle method; saturationThreshold is refused in this mode
    else:
        parameters["saturationThreshold"] = saturation
    spec = PipelineSpec(analysis_level=level).add("segment.tissue_detect", **parameters)
    return StageDefinition(STAGE, spec, writes_layers=(LAYER,))


def geojson_vertex_count(path):
    """The number of ring vertices in a GeoJSON export, closing vertices not counted: what a
    viewer has to draw, and what --simplify-tolerance and --min-hole-area-um2 reduce."""
    import json

    with open(path, encoding="utf-8") as f:
        features = json.load(f)["features"]
    count = 0
    for feature in features:
        geometry = feature["geometry"]
        polygons = geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
        count += sum(len(ring) - 1 for polygon in polygons for ring in polygon)
    return count


def print_progress(name, fraction, done, total):
    print(f"\r{name}: {fraction:6.1%} ({done}/{total} tiles)", end="", file=sys.stderr, flush=True)


def save_overlay(scene, geojson_path, png_path, mode, width=1500):
    """Draws the tissue polygons of the GeoJSON export over a thumbnail of the scene:
    outer boundaries green, holes yellow. A fluorescence thumbnail is the channel maximum,
    stretched to its 99.5th percentile, as grey."""
    import json

    import numpy as np
    from PIL import Image, ImageDraw

    scale = width / scene.rect[2]
    block = scene.read_block(size=(width, 0))
    if mode == "fluorescence":
        grey = block.max(axis=2) if block.ndim == 3 else block
        grey = grey.astype(np.float64)
        top = np.percentile(grey, 99.5)
        if top <= 0:
            top = max(grey.max(), 1.0)
        image = Image.fromarray((np.clip(grey / top, 0, 1) * 255).astype(np.uint8)).convert("RGB")
    else:
        image = Image.fromarray(block).convert("RGB")
    draw = ImageDraw.Draw(image)
    with open(geojson_path, encoding="utf-8") as f:
        features = json.load(f)["features"]
    for feature in features:
        geometry = feature["geometry"]
        polygons = geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
        for polygon in polygons:
            for ring_index, ring in enumerate(polygon):
                points = [(x * scale, y * scale) for x, y in ring]
                draw.line(points + points[:1], fill=(255, 255, 0) if ring_index else (0, 255, 0), width=2)
    image.save(png_path)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("slide", help="slide file")
    parser.add_argument("--driver", help="SlideIO driver (default: from the file extension)")
    parser.add_argument("--scene", type=int, default=0, help="scene index (default 0)")
    parser.add_argument("--workspace", required=True,
                        help="workspace directory; created when missing, reused when it exists")
    parser.add_argument("--out", required=True, help="output directory")
    parser.add_argument("--downsample", type=float, default=32.0,
                        help="target downsample of the analysis level (default 32)")
    parser.add_argument("--level", type=int, help="analysis level; overrides --downsample")
    parser.add_argument("--pixel-size-um", type=float,
                        help="level-0 pixel width in micrometres (default: the slide's; one "
                             f"above {MAX_PIXEL_UM:g} um counts as none)")
    parser.add_argument("--saturation", type=float, default=0.07,
                        help="brightfield only: saturation threshold from 0 to 1 (default 0.07); "
                             "ignored in fluorescence mode")
    parser.add_argument("--mode", choices=("brightfield", "fluorescence"),
                        help="detection mode (default: fluorescence when the scene does not "
                             "have 3 channels, else brightfield); a 3-channel fluorescence "
                             "slide needs --mode fluorescence")
    parser.add_argument("--intensity-threshold", type=float,
                        help="fluorescence only: a fixed cut-off on the channel maximum, in the "
                             "scene's pixel units, instead of the triangle cut-off; required "
                             "for Float32 scenes, since the triangle needs 8- or 16-bit pixels")
    parser.add_argument("--closing-radius", type=int, default=2,
                        help="closing radius in analysis-level pixels, 0 to 127 (default 2)")
    parser.add_argument("--min-area-mm2", type=float, default=0.05,
                        help="drop regions smaller than this, in mm^2 (default 0.05); "
                             "needs the slide's pixel size, else no regions are dropped")
    parser.add_argument("--simplify-tolerance", type=float, default=0.0,
                        help="simplify the outlines to this tolerance in analysis-level pixels, "
                             "0 to 64; 1 removes the pixel staircase (default 0: off)")
    parser.add_argument("--min-hole-area-um2", type=float, default=0.0,
                        help="remove holes smaller than this, in um^2; also drops every region "
                             "smaller than it (default 0: off); needs the slide's pixel size")
    parser.add_argument("--slide-id", default="",
                        help="id written in the exports (default none); not patient-identifying")
    parser.add_argument("--overlay", action="store_true", help="write tissue_overlay.png (needs Pillow)")
    args = parser.parse_args(argv)

    slide = slideio.open_slide(args.slide, args.driver or driver_for(args.slide))
    scene = slide.get_scene(args.scene)
    mode = args.mode or ("brightfield" if scene.num_channels == 3 else "fluorescence")
    if mode == "brightfield" and args.intensity_threshold is not None:
        raise SystemExit("--intensity-threshold applies to --mode fluorescence only")
    if mode == "brightfield" and scene.num_channels != 3:
        raise SystemExit(f"brightfield mode needs an RGB scene; this one has {scene.num_channels} channels")
    print(f"mode: {mode}", flush=True)

    level = args.level if args.level is not None else choose_level(scene, args.downsample)
    if args.pixel_size_um is not None:
        if not math.isfinite(args.pixel_size_um) or args.pixel_size_um <= 0:
            raise SystemExit(f"--pixel-size-um must be positive and finite, got {args.pixel_size_um}")
        pixel_um = args.pixel_size_um
    else:
        pixel_um = pixel_size_um(scene)
    override = workspace_pixel_size(scene, pixel_um)
    if pixel_um is not None:
        print(f"pixel size: {pixel_um:g} um ({'override' if override is not None else 'from the slide'})",
              flush=True)
    minimum_area_px = 0
    minimum_hole_area_px = 0
    if pixel_um is not None:
        minimum_area_px = int(args.min_area_mm2 * 1e6 / (pixel_um * pixel_um))
        minimum_hole_area_px = int(args.min_hole_area_um2 / (pixel_um * pixel_um))
    else:
        reported = scene.resolution[0] * 1e6
        own = slide_own_pixel_um(scene)
        what = (f"an implausible pixel size ({reported:g} um)" if own > 0
                else "no usable pixel size")
        if own > 0:
            print(f"pixel size: {own:g} um (from the slide, implausible; not used for the "
                  f"size filters)", flush=True)
        else:
            print("pixel size: none (the slide has no usable pixel size)", flush=True)
        print(f"the slide reports {what}: --min-area-mm2 is ignored; pass --pixel-size-um "
              f"to set it", file=sys.stderr)
        if own > 0:
            print("the micrometre columns of the CSV and GeoJSON follow the slide's reported "
                  "value; --pixel-size-um fixes both", file=sys.stderr)
        else:
            print("the CSV and GeoJSON have no micrometre columns; --pixel-size-um adds them",
                  file=sys.stderr)
        if args.min_hole_area_um2 > 0:
            print(f"the slide reports {what}: --min-hole-area-um2 is ignored", file=sys.stderr)

    definition = tissue_stage(level, mode, args.saturation, args.intensity_threshold,
                             args.closing_radius, minimum_area_px,
                             args.simplify_tolerance, minimum_hole_area_px)
    if os.path.isdir(args.workspace) and os.listdir(args.workspace):
        ws = Workspace.open(args.workspace, slide=scene, scene=args.scene,
                            pixel_size_um=override)
    else:
        ws = Workspace.create(args.workspace, scene, scene=args.scene, pixel_size_um=override)

    with ws:
        if override is None and ws.pixel_size_overridden:
            ws.clear_pixel_size()      # an earlier run's override must not reach these exports
        ws.declare_layer(LAYER)
        # Unchanged parameters keep an earlier run; changed ones replace the stage and
        # mark it stale, so run_stage below recomputes it.
        ws.declare_stage(definition)
        info = scene.get_zoom_level_info(level)
        print(f"analysis level {level}: {info.size.width} x {info.size.height} pixels "
              f"(downsample {1.0 / info.scale:.1f})", flush=True)

        result = ws.run_stage(STAGE, progress=print_progress)
        print(file=sys.stderr)
        print(f"stage {result.name}: {result.objects_written} regions written")

        # Every measurement the layer has: an empty layer has none, so asking for "area" by
        # name would be refused when no tissue was found.
        summary = ws.summary(layer=LAYER)
        print(f"{summary.count} tissue regions")
        if summary.count:
            area = summary.measurements["area"]
            total_px = area.mean * area.count
            print(f"total tissue area: {total_px:,.0f} level-0 px", end="")
            if pixel_um is not None:
                print(f" = {total_px * pixel_um * pixel_um / 1e6:.2f} mm^2", end="")
            scene_px = scene.rect[2] * scene.rect[3]
            print(f" ({total_px / scene_px:.1%} of the scene)")

            table = ws.dataframe(layer=LAYER).sort_values("area", ascending=False)
            columns = [c for c in ("id", "x", "y", "width", "height", "area", "area.um2") if c in table]
            print(table[columns].head(10).to_string(index=False))

        os.makedirs(args.out, exist_ok=True)
        ws.export([ExportSpec.geojson("tissue.geojson", LAYER),
                   ExportSpec.csv("tissue.csv", LAYER)], args.out, slide_id=args.slide_id)
        with open(os.path.join(args.out, "tissue_pipeline.json"), "w", encoding="utf-8") as f:
            f.write(PipelineFile.from_workspace(ws)
                    .add_export(ExportSpec.geojson("tissue.geojson", LAYER))
                    .add_export(ExportSpec.csv("tissue.csv", LAYER)).to_json())
        print(f"wrote {args.out}/tissue.geojson, tissue.csv, tissue_pipeline.json")
        print(f"{geojson_vertex_count(os.path.join(args.out, 'tissue.geojson')):,} outline vertices "
              f"in tissue.geojson")

    if args.overlay:
        save_overlay(scene, os.path.join(args.out, "tissue.geojson"),
                     os.path.join(args.out, "tissue_overlay.png"), mode)
        print(f"wrote {args.out}/tissue_overlay.png")


if __name__ == "__main__":
    main()
