"""Multiresolution segmentation of a slide at several scales, side by side.

Runs the library's segment.multiresolution operation once per --scale value, each run its
own stage and layer of one workspace, and writes:

  <out>/regions_<scale>.geojson   each scale's regions as polygons (level-0 pixel
                                  coordinates); slideio-view imports it with
                                  File > Import Annotations...
  <out>/regions_<scale>.csv       one row per region with its measurements
  <out>/pipeline.json             every stage and export, to repeat the sweep with the CLI
  <out>/scales.png                the scales side by side: each one's region outlines over
                                  the image (the ROI), at most 512 pixels wide per panel
  <out>/workspace/                the workspace (unless --workspace names another)

"Multiresolution" is the literature's name (Baatz and Schäpe, 2000), not a reference to
pyramid levels: the operation runs at one analysis level. It cuts the image into small
seeds, then merges neighbouring segments for as long as the merged segment stays
homogeneous enough. `scale` is that bound: a larger scale lets segments grow further, so it
gives fewer, larger regions over the same pixels. colourWeight balances colour against
shape in the homogeneity, and compactnessWeight balances compact against smooth shapes.
The seed scale is derived by the operation from its memory ceiling.

Tissue: when the workspace has a layer named "tissue", every scale is restricted to its
regions and tiles outside them are never read. Run tissue_detection.py with the same
--workspace first to get one; without it the whole scene (or --roi) is segmented.

Example:

  python multiresolution_segmentation.py tile.png --out mrs --scale 10,50,200

  # restricted to the tissue
  python tissue_detection.py slide.svs --workspace mrs/workspace --out tissue
  python multiresolution_segmentation.py slide.svs --out mrs --level 2

A whole slide at level 0 can exceed the operation's memory ceiling; the library then refuses
the run before it starts. Use a coarser --level or an --roi.

Slide paths end up in logs and export files; keep them in storage cleared for that.
"""

import argparse
import math
import os
import sys

import slideio
from slideio_processor import (ExportSpec, PipelineFile, PipelineSpec, ProcessorError,
                               StageDefinition, Workspace)

# SlideIO has no automatic driver: pick one from the file name.
_DRIVERS = [
    (".ome.tiff", "OMETIFF"), (".ome.tif", "OMETIFF"),
    (".svs", "SVS"), (".afi", "AFI"), (".scn", "SCN"), (".czi", "CZI"), (".zvi", "ZVI"),
    (".dcm", "DCM"), (".ndpi", "NDPI"), (".vsi", "VSI"), (".qptiff", "QPTIFF"),
    (".tif", "GDAL"), (".tiff", "GDAL"), (".png", "GDAL"), (".jpg", "GDAL"), (".jpeg", "GDAL"),
]


# The layer tissue_detection.py writes. When the workspace has it, the sweep stays inside it.
TISSUE_LAYER = "tissue"


def driver_for(path):
    lower = path.lower()
    for suffix, driver in _DRIVERS:
        if lower.endswith(suffix):
            return driver
    raise SystemExit(f"cannot tell the SlideIO driver of {path!r}; pass --driver")


def scale_tag(scale):
    """The scale as it appears in stage, layer and file names: 20.0 -> "20", 12.5 -> "12_5"."""
    return format(scale, "g").replace(".", "_")


def parse_scales(text):
    """--scale: a comma-separated list of finite numbers above 0, in the order given."""
    scales, tags = [], set()
    for item in text.split(","):
        item = item.strip()
        try:
            value = float(item)
        except ValueError:
            raise argparse.ArgumentTypeError(f"--scale: {item!r} is not a number") from None
        if not math.isfinite(value) or value <= 0:
            raise argparse.ArgumentTypeError(f"--scale: {item!r} must be finite and above 0")
        tag = scale_tag(value)
        if "e" in tag:
            raise argparse.ArgumentTypeError(f"--scale: {item!r} is too large or too small "
                                             f"to name a layer; write it without an exponent")
        if tag in tags:
            raise argparse.ArgumentTypeError(f"--scale: {item!r} is given twice")
        tags.add(tag)
        scales.append(value)
    return scales


def parse_roi(text):
    """--roi: x,y,width,height in level-0 pixels."""
    try:
        x, y, w, h = (int(part) for part in text.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"--roi must be x,y,width,height in level-0 pixels, got {text!r}") from None
    if w <= 0 or h <= 0:
        raise argparse.ArgumentTypeError(f"--roi: width and height must be above 0, got {text!r}")
    return (x, y, w, h)


def stage_definition(scale, level, roi, colour_weight, compactness_weight, minimum_region_px,
                     restrict_to_layer=None):
    """Stage mrs_<tag> writing layer regions_<tag>: one run of the operation at one scale,
    restricted to the objects of restrict_to_layer when it is given."""
    tag = scale_tag(scale)
    parameters = {"scale": scale,
                  "colourWeight": colour_weight,
                  "compactnessWeight": compactness_weight}
    if minimum_region_px > 0:
        parameters["minimumRegionSizePx"] = minimum_region_px   # a check, not a filter
    spec = PipelineSpec(analysis_level=level, roi=roi).add("segment.multiresolution", **parameters)
    return StageDefinition(f"mrs_{tag}", spec, writes_layers=(f"regions_{tag}",),
                           restrict_to_layer=restrict_to_layer)


def print_progress(name, fraction, done, total):
    print(f"\r{name}: {fraction:6.1%} ({done}/{total} tiles)", end="", file=sys.stderr, flush=True)


CAPTION_PX = 24


def save_scales_overlay(scene, roi, scales, out_dir, panel_width=512):
    """Draws each scale's regions over the ROI (the whole scene when roi is None), one panel
    per scale, left to right, captioned with the scale and its region count. Writes
    <out_dir>/scales.png and returns its path."""
    import json

    import numpy as np
    from PIL import Image, ImageDraw

    x0, y0, width, height = roi if roi is not None else scene.rect
    w = min(panel_width, width)
    k = w / width
    block = scene.read_block(rect=(x0, y0, width, height), size=(w, 0))
    if block.ndim == 3 and block.shape[2] > 3:
        block = block[:, :, :3]
    if block.dtype != np.uint8:      # 16-bit or float scenes: stretch to 8 bits for display
        block = block.astype(np.float64)
        top = max(np.percentile(block, 99.5), 1e-12)
        block = (np.clip(block / top, 0, 1) * 255).astype(np.uint8)
    picture = Image.fromarray(block).convert("RGB")
    h = picture.height

    sheet = Image.new("RGB", (w * len(scales), h + CAPTION_PX), "white")
    draw = ImageDraw.Draw(sheet)
    for index, scale in enumerate(scales):
        tag = scale_tag(scale)
        left = index * w
        sheet.paste(picture, (left, CAPTION_PX))
        with open(os.path.join(out_dir, f"regions_{tag}.geojson"), encoding="utf-8") as f:
            features = json.load(f)["features"]
        for feature in features:
            geometry = feature["geometry"]
            polygons = (geometry["coordinates"] if geometry["type"] == "MultiPolygon"
                        else [geometry["coordinates"]])
            for polygon in polygons:
                outer = polygon[0]          # holes are not drawn
                points = [(left + (x - x0) * k, CAPTION_PX + (y - y0) * k) for x, y in outer]
                draw.line(points + points[:1], fill=(0, 255, 0), width=1)
        draw.text((left + 4, 6), f"scale {tag}: {len(features)} regions", fill="black")
    path = os.path.join(out_dir, "scales.png")
    sheet.save(path)
    return path


def _weight(option):
    def parse(text):
        try:
            value = float(text)
        except ValueError:
            raise argparse.ArgumentTypeError(f"{option}: {text!r} is not a number") from None
        if not 0.0 <= value <= 1.0:
            raise argparse.ArgumentTypeError(f"{option} must be from 0 to 1, got {text!r}")
        return value
    return parse


def _non_negative_int(option):
    def parse(text):
        try:
            value = int(text)
        except ValueError:
            raise argparse.ArgumentTypeError(f"{option}: {text!r} is not a whole number") from None
        if value < 0:
            raise argparse.ArgumentTypeError(f"{option} must not be negative, got {text!r}")
        return value
    return parse


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("slide", help="slide or image file")
    parser.add_argument("--driver", help="SlideIO driver (default: from the file extension)")
    parser.add_argument("--scene", type=_non_negative_int("--scene"), default=0,
                        help="scene index (default 0)")
    parser.add_argument("--level", type=_non_negative_int("--level"), default=0,
                        help="analysis level (default 0, full resolution)")
    parser.add_argument("--roi", type=parse_roi,
                        help="x,y,width,height in level-0 pixels (default: the whole scene)")
    parser.add_argument("--scale", type=parse_scales, default=[20.0, 50.0, 100.0],
                        help="comma-separated scales, one run each (default 20,50,100)")
    parser.add_argument("--colour-weight", type=_weight("--colour-weight"), default=0.9,
                        help="weight of colour against shape, 0 to 1 (default 0.9)")
    parser.add_argument("--compactness-weight", type=_weight("--compactness-weight"), default=0.5,
                        help="weight of compactness against smoothness, 0 to 1 (default 0.5)")
    parser.add_argument("--minimum-region-px", type=_non_negative_int("--minimum-region-px"),
                        default=0,
                        help="the finest region size, in analysis-level pixels, you intend to "
                             "resolve; not a filter: the library refuses the run when it is "
                             "below the seed scale (default 0: no check)")
    parser.add_argument("--out", required=True, help="output directory")
    parser.add_argument("--workspace", help="workspace directory (default <out>/workspace); "
                                            "created when missing, reused when it exists")
    parser.add_argument("--slide-id", default="",
                        help="id written in the exports (default none); not patient-identifying")
    args = parser.parse_args(argv)

    slide = slideio.open_slide(args.slide, args.driver or driver_for(args.slide))
    scene = slide.get_scene(args.scene)
    if args.roi is not None:
        # The library clips an ROI to the scene by itself; clip it here too, so the overlay
        # is drawn at the size of what was segmented, and say so.
        x, y, w, h = args.roi
        sx, sy, sw, sh = scene.rect
        left, top = max(x, sx), max(y, sy)
        right, bottom = min(x + w, sx + sw), min(y + h, sy + sh)
        if right <= left or bottom <= top:
            parser.error(f"--roi {x},{y},{w},{h} does not overlap the scene "
                         f"({sx},{sy},{sw},{sh})")
        clipped = (left, top, right - left, bottom - top)
        if clipped != args.roi:
            print(f"--roi clipped to the scene: {','.join(str(v) for v in clipped)}",
                  file=sys.stderr)
        args.roi = clipped
    workspace =args.workspace or os.path.join(args.out, "workspace")
    os.makedirs(args.out, exist_ok=True)
    if os.path.isdir(workspace) and os.listdir(workspace):
        ws = Workspace.open(workspace, slide=scene, scene=args.scene)
    else:
        ws = Workspace.create(workspace, scene, scene=args.scene)

    with ws:
        # A tissue layer in the workspace (tissue_detection.py run with this --workspace)
        # restricts every scale to the tissue: tiles outside it are never read.
        tissue = next((layer for layer in ws.layers if layer.name == TISSUE_LAYER), None)
        restrict = TISSUE_LAYER if tissue is not None else None
        if tissue is None:
            print(f"no layer '{TISSUE_LAYER}' in the workspace: segmenting the whole "
                  f"{'ROI' if args.roi else 'scene'}")
        elif tissue.object_count == 0:
            print(f"layer '{TISSUE_LAYER}' is empty: no tissue, so every scale finds no regions")
        else:
            count = tissue.object_count
            print(f"restricted to layer '{TISSUE_LAYER}' ({count} region{'s' if count != 1 else ''})")

        exports = []
        for scale in args.scale:
            tag = scale_tag(scale)
            layer = f"regions_{tag}"
            definition = stage_definition(scale, args.level, args.roi, args.colour_weight,
                                          args.compactness_weight, args.minimum_region_px,
                                          restrict)
            try:
                ws.declare_layer(layer)
                ws.declare_stage(definition)
                ws.run_stage(definition.name, progress=print_progress)
            except ProcessorError as exc:
                print(file=sys.stderr)
                raise SystemExit(f"scale {tag}: {exc}") from exc
            print(file=sys.stderr)
            # Every measurement the layer has: an empty layer has none.
            summary = ws.summary(layer=layer)
            if summary.count:
                area = summary.measurements["area"]
                print(f"scale {tag}: {summary.count} regions, mean area {area.mean:,.0f} px")
            else:
                print(f"scale {tag}: 0 regions")
            exports += [ExportSpec.geojson(f"{layer}.geojson", layer),
                        ExportSpec.csv(f"{layer}.csv", layer)]

        ws.export(exports, args.out, slide_id=args.slide_id)
        pipeline = PipelineFile.from_workspace(ws)
        for spec in exports:
            pipeline.add_export(spec)
        with open(os.path.join(args.out, "pipeline.json"), "w", encoding="utf-8") as f:
            f.write(pipeline.to_json())
        print(f"wrote {len(exports)} exports and pipeline.json to {args.out}")
    print(f"wrote {save_scales_overlay(scene, args.roi, args.scale, args.out)}")


if __name__ == "__main__":
    main()
