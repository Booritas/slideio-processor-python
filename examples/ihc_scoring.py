"""IHC scoring of an H-DAB whole-slide image with slideio-processor.

Runs five stages in one workspace, and one more for each of --tissue-distance,
--neighbour-radius-um and --density, all from the library's built-in operations:

  tissue    segment.tissue_detect at a coarse level, as in nucleus_segmentation.py
  nuclei    at full resolution, restricted to the tissue: the H&E chain of
            nucleus_segmentation.py, with the colours separated into hematoxylin and DAB and
            the two added, so that a nucleus stained with DAB alone is found too
  cells     segment.expand_cells grows each nucleus by --cell-radius-um, and measures the
            nucleus, the cytoplasm and the whole cell on the hematoxylin and DAB planes;
            --cell-growth propagation takes the cheapest path over the hematoxylin plane, so
            that with a sufficient --cell-intensity-weight the border between two neighbours
            falls on a pale line; --cell-intensity-ceiling keeps the soft edge of a dark
            nucleus from holding its cell back; --membrane-width-um also measures a band of
            that width inside the cell's edge, the membrane, and how much of its ring is stained
  classify  object.threshold_classes: each cell is negative, weak, moderate or strong by the
            mean DAB optical density of its --compartment and the three --cutoffs
  score     object.score: cells, positive cells, positivity, H-score and Allred score of
            each tissue region
  relate    only with --tissue-distance. object.relate: each cell gets its tissue region as
            its parent, and its signed distance to the tissue edge
  neighbours  only with --neighbour-radius-um. object.neighbours: how many cells lie within
            that radius of each cell, edge to edge, how many touch it and how far the nearest
            is; --neighbour-class counts only the cells of one class
  density   only with --density. object.density: the number of cells in each square of that
            side, by each cell's anchor pixel, as a raster

and writes:

  <out>/cells.geojson      the cells as polygons (level-0 pixel coordinates)
  <out>/cells.csv          one row per cell with its measurements
  <out>/tissue.csv         one row per tissue region with its scores (<prefix>.*)
  <out>/ihc_pipeline.json  the stages and the exports as a pipeline file
  <out>/density.tif        only with --density: the grid of cell counts, one sample per square

The default cut-offs are a starting point, not a validated threshold: calibrate them per
marker, scanner and staining protocol. See ihc_scoring.md.

Example:
    python ihc_scoring.py slide.svs --workspace ws --out out --roi 2200,4500,1000,1000

Slide paths and the slide id end up in logs and export files; keep them in storage covered
by the deployment's HIPAA Security Rule and GDPR controls, and choose a --slide-id that is
not patient-identifying.
"""

import argparse
import importlib.util
import math
import os
import sys

import slideio
from slideio_processor import (AttachmentFilter, Configuration, ExportSpec, LayerRasterContent,
                               ObjectQuery, ObjectRule, PipelineFile, PipelineSpec,
                               StageDefinition, Workspace)


def _sibling(name):
    """The example script name.py next to this one, imported by path."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), name + ".py")
    spec = importlib.util.spec_from_file_location(name + "_example", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


nucleus = _sibling("nucleus_segmentation")
resolve_pixel_size = nucleus.resolve_pixel_size
open_or_create_workspace = nucleus.open_or_create_workspace

# Hematoxylin and DAB absorbance vectors (Ruifrok and Johnston 2001): plane 0, plane 1.
HDAB = [0.650, 0.704, 0.286, 0.268, 0.570, 0.776]
DECONVOLUTION = {"vectors": HDAB, "stainName0": "Hematoxylin", "stainName1": "DAB"}

TISSUE = nucleus.TISSUE
NUCLEI = nucleus.NUCLEI
CELLS = "cells"
CLASSIFY = "classify"
SCORE = "score"
RELATE = "relate"
NEIGHBOURS = "neighbours"
DENSITY = "density"        # the stage and the raster it writes
CLASSES = ["negative", "weak", "moderate", "strong"]
DEFAULT_CUTOFFS = (0.15, 0.4, 0.7)
COMPARTMENTS = ("nucleus", "cytoplasm", "cell", "membrane")
MAX_MEMBRANE_WIDTH_PX = 32  # the library's limit for membraneWidthPx
# Not the first of --cutoffs: new cut-offs would then run the cells stage again.
DEFAULT_MEMBRANE_THRESHOLD = 0.15
GROWTH_MODES = ("distance", "propagation")
# The standard measurements and PlaneMean, which records <compartment>.plane.<i>.mean.
CELL_MEASUREMENTS = ("Area,Perimeter,Centroid,BoundingBox,IntensityMean,IntensityStdDev,"
                     "IntensityMin,IntensityMax,Shape,PlaneMean")


def nuclei_stage(roi, pixel_um, args, threshold):
    """The H&E nuclei stage of nucleus_segmentation.py on hematoxylin plus DAB. A positive
    nucleus can hold so much DAB that no hematoxylin is left to see, so the hematoxylin plane
    alone would miss the very cells the score counts. pixel.math adds the DAB plane to both:
    plane 0, which the watershed floods, becomes their sum."""
    stage = nucleus.nuclei_stage(roi, pixel_um, args, "brightfield", threshold=threshold)
    spec = PipelineSpec(analysis_level=0, roi=roi)
    for name, parameters in stage.pipeline.operations:
        if name != "pixel.stain_deconvolution":
            spec.add(name, **parameters)
            continue
        spec.add(name, **DECONVOLUTION)
        spec.add("pixel.math", operation="Add", operand="Plane", plane=1)
    return StageDefinition(NUCLEI, spec, writes_layers=(NUCLEI,), restrict_to_layer=TISSUE)


def membrane_width_px(width_um, pixel_um):
    """The width of the membrane band in pixels, at least 1. ValueError above the limit."""
    width_px = max(1, round(width_um / pixel_um))
    if width_px > MAX_MEMBRANE_WIDTH_PX:
        raise ValueError(f"--membrane-width-um {width_um:g} is {width_px} px at {pixel_um:g} um "
                         f"per pixel; the limit is {MAX_MEMBRANE_WIDTH_PX} px")
    return width_px


def cells_stage(roi, pixel_um, cell_radius_um, max_nucleus_size_um, growth="distance",
                intensity_weight=None, intensity_ceiling=None, membrane_width_px=None,
                membrane_threshold=None):
    parameters = dict(
        nuclei=NUCLEI, radiusPx=max(1, round(cell_radius_um / pixel_um)),
        # A nucleus above this gets no cell; the nuclei stage keeps none wider.
        maximumNucleusSizePx=max(2, math.ceil(max_nucleus_size_um / pixel_um)),
        targetLayer=CELLS, measurements=CELL_MEASUREMENTS)
    # Distance adds no key, so that a workspace from before the option stays up to date.
    if growth == "propagation":
        parameters.update(growth="Propagation", intensityWeight=intensity_weight)
        if intensity_ceiling is not None:
            parameters.update(intensityCeiling=intensity_ceiling)
    # No width adds no key either. Plane 1 of the deconvolution is DAB.
    if membrane_width_px is not None:
        if membrane_threshold is None:
            membrane_threshold = DEFAULT_MEMBRANE_THRESHOLD
        parameters.update(membraneWidthPx=membrane_width_px, membranePlane=1,
                          membraneThreshold=membrane_threshold)
    spec = (PipelineSpec(analysis_level=0, roi=roi)
            .add("pixel.stain_deconvolution", **DECONVOLUTION)
            .add("segment.expand_cells", **parameters))
    return StageDefinition(
        CELLS, spec, writes_layers=(CELLS,), restrict_to_layer=TISSUE,
        reads_layers_as_raster={NUCLEI: (NUCLEI, LayerRasterContent.OBJECT_ANCHOR)})


def classify_stage(compartment, cutoffs):
    # Plane 1 of the deconvolution is DAB.
    rule = ObjectRule.threshold_classes(f"{compartment}.plane.1.mean", cutoffs, CLASSES)
    return StageDefinition(CLASSIFY, selects_objects=ObjectQuery(layer=CELLS), object_rule=rule)


def score_stage(prefix):
    return StageDefinition(SCORE, selects_objects=ObjectQuery(layer=TISSUE),
                           depends_on=(CLASSIFY,), reads_layers=(CELLS,),
                           object_rule=ObjectRule.score(CELLS, CLASSIFY, len(CLASSES), prefix))


def relate_stage():
    """Attaches each cell to its tissue region and records its distance to the region's boundary:
    tissue.inside, and tissue.distance and .centroidDistance, positive inside. It depends on no
    classifier, so new cut-offs leave it up to date."""
    return StageDefinition(RELATE, selects_objects=ObjectQuery(layer=CELLS), reads_layers=(TISSUE,),
                           object_rule=ObjectRule.relate(TISSUE, prefix="tissue"))


def neighbours_stage(radius_px, label):
    """The cells within radius_px of each cell, or with a label only those of that class. Without
    one the stage does not depend on the classifier, so new cut-offs leave it up to date."""
    rule = ObjectRule.neighbours(radius_px, label=label or "",
                                 labelled_by=CLASSIFY if label else "")
    return StageDefinition(NEIGHBOURS, selects_objects=ObjectQuery(layer=CELLS),
                           depends_on=(CLASSIFY,) if label else (), object_rule=rule)


def density_stage(cell_size_um):
    """The number of cells in each square of cell_size_um, by each cell's anchor pixel, written
    to the density raster (float64, one plane). It depends on no classifier, so new cut-offs
    leave it up to date."""
    return StageDefinition(DENSITY, selects_objects=ObjectQuery(layer=CELLS),
                           object_rule=ObjectRule.density(cell_size_um=cell_size_um),
                           writes_raster=DENSITY)


def _cutoffs(text):
    try:
        values = [float(v) for v in text.split(",")]
    except ValueError:
        values = []
    if (len(values) != len(CLASSES) - 1 or not all(math.isfinite(v) for v in values)
            or not values[0] < values[1] < values[2]):
        raise argparse.ArgumentTypeError(f"must be three ascending numbers a,b,c, got {text!r}")
    return values


def _positive(text):
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number: {text!r}") from None
    if not math.isfinite(value) or value <= 0:
        raise argparse.ArgumentTypeError(f"must be positive and finite, got {text}")
    return value


def _weight(text):
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number: {text!r}") from None
    if not math.isfinite(value) or value < 0:
        raise argparse.ArgumentTypeError("must be finite and not negative, in pixels per unit of "
                                         f"hematoxylin optical density, got {text}")
    return value


def _optical_density(text, stain):
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number: {text!r}") from None
    if not math.isfinite(value):
        raise argparse.ArgumentTypeError(
            f"must be finite, in {stain} optical density, got {text}")
    return value


def _ceiling(text):
    return _optical_density(text, "hematoxylin")


def _dab_threshold(text):
    return _optical_density(text, "DAB")


def check_growth(args, parser):
    """Refuses propagation without a weight, and a weight or a ceiling without propagation.
    Weight 0 is a weight, and ceiling 0 a ceiling."""
    if args.cell_growth == "propagation" and args.cell_intensity_weight is None:
        parser.error("--cell-intensity-weight is required with --cell-growth propagation "
                     "(pixels per unit of hematoxylin optical density)")
    if args.cell_growth == "distance" and args.cell_intensity_weight is not None:
        parser.error("--cell-intensity-weight applies only with --cell-growth propagation "
                     "(pixels per unit of hematoxylin optical density)")
    if args.cell_growth == "distance" and args.cell_intensity_ceiling is not None:
        parser.error("--cell-intensity-ceiling applies only with --cell-growth propagation "
                     "(hematoxylin optical density)")


def check_membrane(args, parser):
    """Refuses the membrane compartment, and a membrane threshold, without a width."""
    if args.membrane_width_um is not None:
        return
    if args.compartment == "membrane":
        parser.error("--membrane-width-um is required with --compartment membrane (micrometres)")
    if args.membrane_threshold is not None:
        parser.error("--membrane-threshold applies only with --membrane-width-um "
                     "(DAB optical density)")


def check_neighbours(args, parser):
    """Refuses a neighbour class without a radius."""
    if args.neighbour_class is not None and args.neighbour_radius_um is None:
        parser.error("--neighbour-class applies only with --neighbour-radius-um (micrometres)")


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("slide", help="H-DAB stained brightfield (RGB) slide file")
    parser.add_argument("--driver", help="SlideIO driver (default: from the file extension)")
    parser.add_argument("--scene", type=int, default=0, help="scene index (default 0)")
    parser.add_argument("--workspace", required=True,
                        help="workspace directory; created when missing, reused when it exists")
    parser.add_argument("--out", required=True, help="output directory")
    parser.add_argument("--roi", help="x,y,width,height in level-0 pixels (default: all the tissue)")
    parser.add_argument("--pixel-size-um", type=_positive,
                        help="level-0 pixel width in micrometres (default: the slide's, or "
                             f"{nucleus.ASSUMED_PIXEL_UM} when it reports none or an "
                             "implausible one)")
    parser.add_argument("--slide-id", default="",
                        help="id written in the exports (default none); not patient-identifying")
    parser.add_argument("--cutoffs", type=_cutoffs, default=list(DEFAULT_CUTOFFS),
                        help="three DAB optical-density cut-offs a,b,c between negative, weak, "
                             "moderate and strong (default 0.15,0.4,0.7)")
    parser.add_argument("--compartment", choices=COMPARTMENTS, default="nucleus",
                        help="where the DAB is read: nucleus, cytoplasm, cell or membrane; "
                             "membrane needs --membrane-width-um (default %(default)s)")
    parser.add_argument("--cell-radius-um", type=_positive, default=3.0,
                        help="how far a cell reaches beyond its nucleus (default %(default)s um)")
    parser.add_argument("--cell-growth", choices=GROWTH_MODES, default="distance",
                        help="how a cell grows from its nucleus: distance, to --cell-radius-um in "
                             "every direction, or propagation, the cheapest path over the "
                             "hematoxylin plane: a pale line or gap costs more to cross, so "
                             "with a sufficient weight, about radius in pixels / (2 x contrast), "
                             "the border between two neighbours falls on it, and with one well "
                             "above that a cell stops at unstained tissue; too high a weight "
                             "keeps the cell on its nucleus wherever the plane varies around "
                             "it, the nucleus's own soft edge included unless "
                             "--cell-intensity-ceiling is set (default %(default)s; "
                             "propagation needs --cell-intensity-weight)")
    parser.add_argument("--cell-intensity-weight", type=_weight,
                        help="propagation only: pixels per unit of hematoxylin optical density; "
                             "about radius in pixels / (2 x contrast), contrast in optical "
                             "density; higher makes a pale line costlier to cross, too high "
                             "keeps the cell on its nucleus wherever the plane varies around "
                             "it, the nucleus's own soft edge included unless "
                             "--cell-intensity-ceiling is set")
    parser.add_argument("--cell-intensity-ceiling", type=_ceiling,
                        help="with propagation: hematoxylin optical density above which denser "
                             "stain costs no more along the path; set it at the cytoplasm's "
                             "typical value, so that a dark or soft-edged nucleus does not hold "
                             "its cell back; cytoplasm.plane.0.mean of a distance run is a rough "
                             "guide that reads high around soft dark nuclei; too low a value "
                             "takes contrast from the gaps (see ihc_scoring.md, section 3.4)")
    parser.add_argument("--membrane-width-um", type=_positive,
                        help="width in micrometres of the membrane, a band inside the cell's "
                             "edge; about the membrane's thickness on the slide, 1 to 32 pixels "
                             "after conversion; with it the cytoplasm excludes the band and "
                             "cells.csv carries membrane.* and membrane.completeness (default: "
                             "no membrane)")
    parser.add_argument("--membrane-threshold", type=_dab_threshold,
                        help="DAB optical density that the mean of a sector of the membrane must "
                             "reach to count the ring as stained there, for "
                             "membrane.completeness; refused without --membrane-width-um "
                             f"(default {DEFAULT_MEMBRANE_THRESHOLD})")
    parser.add_argument("--tissue-distance", action="store_true",
                        help="attach each cell to its tissue region and record its distance to the "
                             "tissue edge: the columns relate/tissue.inside, .distance.um and "
                             ".centroidDistance.um of cells.csv (default: no relate stage)")
    parser.add_argument("--neighbour-radius-um", type=_positive,
                        help="radius in micrometres, measured edge to edge, within which another "
                             "cell counts as a neighbour; fills the columns "
                             "neighbours/neighbours.count, .touching, .distance.um and "
                             ".centroidDistance.um of cells.csv, the distances in "
                             "micrometres (default: no neighbours stage)")
    parser.add_argument("--neighbour-class", choices=CLASSES,
                        help="count only the cells of this class, as the classify stage grades "
                             "them; refused without --neighbour-radius-um")
    parser.add_argument("--density", type=_positive, metavar="UM",
                        help="side in micrometres of the squares of a density grid: the number "
                             "of cells in each square over the whole scene, written to "
                             "density.tif, one sample per square (default: no density stage)")
    parser.add_argument("--prefix", default="ki67",
                        help="prefix of the score columns of tissue.csv (default %(default)s)")
    parser.add_argument("--threshold-method", choices=nucleus.THRESHOLD_METHODS,
                        help="how the threshold of the nuclei is set (default "
                             "multi-otsu; see nucleus_segmentation.md)")
    parser.add_argument("--hematoxylin-threshold", type=float,
                        help="a fixed cut-off for a nucleus pixel, in the optical density of "
                             "hematoxylin plus DAB, selecting --threshold-method fixed")
    parser.add_argument("--nucleus-diameter-um", type=_positive, default=3.0,
                        help="diameter of the smaller nuclei to find (default %(default)s um)")
    return parser


def nucleus_arguments(args):
    """The nucleus example's arguments: its defaults, with the forwarded options."""
    forwarded = nucleus.build_parser().parse_args(["-", "--workspace", "-", "--out", "-"])
    for name in ("threshold_method", "hematoxylin_threshold", "nucleus_diameter_um"):
        setattr(forwarded, name, getattr(args, name))
    return forwarded


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    check_growth(args, parser)
    check_membrane(args, parser)
    check_neighbours(args, parser)

    slide = slideio.open_slide(args.slide, args.driver or nucleus.driver_for(args.slide))
    scene = slide.get_scene(args.scene)
    if scene.num_channels != 3:
        raise SystemExit(f"IHC scoring needs an RGB scene; this one has {scene.num_channels} "
                         f"channel(s)")
    roi = nucleus.parse_roi(args.roi) if args.roi else None

    pixel_um, override = resolve_pixel_size(args, scene)
    print(f"pixel size: {pixel_um:g} um ({'override' if override is not None else 'from the slide'})",
          flush=True)
    membrane_px = None
    if args.membrane_width_um is not None:
        try:
            membrane_px = membrane_width_px(args.membrane_width_um, pixel_um)
        except ValueError as e:
            parser.error(str(e))
        print(f"membrane: {membrane_px} px", flush=True)

    nuclei_args = nucleus_arguments(args)
    threshold = nucleus.resolve_threshold(nuclei_args, "brightfield",
                                          str(scene.get_channel_data_type(0)), pixel_um)
    print(f"threshold: {nucleus.describe_threshold(*threshold)}", flush=True)
    tissue_minimum = nucleus.tissue_minimum_px(pixel_um, scene.rect[2], scene.rect[3])
    definitions = [
        nucleus.tissue_stage(nucleus.coarse_level(scene, 32.0), "brightfield", tissue_minimum),
        nuclei_stage(roi, pixel_um, nuclei_args, threshold),
        cells_stage(roi, pixel_um, args.cell_radius_um, nuclei_args.max_nucleus_size_um,
                    args.cell_growth, args.cell_intensity_weight, args.cell_intensity_ceiling,
                    membrane_px, args.membrane_threshold),
        classify_stage(args.compartment, args.cutoffs),
        score_stage(args.prefix),
    ]
    if args.tissue_distance:
        definitions.append(relate_stage())
    if args.neighbour_radius_um is not None:
        definitions.append(neighbours_stage(args.neighbour_radius_um / pixel_um,
                                            args.neighbour_class))
    if args.density is not None:
        definitions.append(density_stage(args.density))
    halo = nucleus.chain_halo_px(pixel_um, nuclei_args, "brightfield", threshold)
    tile = nucleus.tile_size_px(halo)
    print(f"tile: {tile} px (nuclei chain halo {halo} px)", flush=True)
    configuration = Configuration(tile_size=(tile, tile), tile_size_from_slide=False)

    ws = open_or_create_workspace(args, scene, configuration, override)

    with ws:
        if override is None and ws.pixel_size_overridden:
            ws.clear_pixel_size()      # an earlier run's override must not reach these exports
        ws.declare_layer(TISSUE)
        ws.declare_layer(CELLS, parent=TISSUE)
        ws.declare_layer(NUCLEI, parent=CELLS)
        if args.density is not None:
            ws.declare_raster(DENSITY, "float64")
        # Unchanged parameters keep an earlier run; changed ones replace the stage and mark
        # it, and the stages after it, stale.
        for definition in definitions:
            ws.declare_stage(definition)
        for definition in definitions:
            nucleus.run_if_needed(ws, definition.name)
            if definition.name == TISSUE and ws.summary(layer=TISSUE, measurements=[]).count == 0:
                print("no tissue found: the later stages read nothing outside the tissue regions; "
                      "check --pixel-size-um", file=sys.stderr, flush=True)
        # An earlier run's relate or neighbours stage stays declared. Its figures stay in the
        # exports until the cells stage runs again.
        if not args.tissue_distance and any(
                info.name == RELATE and info.stale for info in ws.stages):
            print("relate stage is stale: its figures in cells.csv are outdated or missing; "
                  "pass --tissue-distance to refresh them", file=sys.stderr, flush=True)
        if args.neighbour_radius_um is None and any(
                info.name == NEIGHBOURS and info.stale for info in ws.stages):
            print("neighbours stage is stale: its figures in cells.csv are outdated or missing; "
                  "pass --neighbour-radius-um to refresh them", file=sys.stderr, flush=True)

        groups = ws.summarise(layer=CELLS, group_by=("labels_of", CLASSIFY))["groups"]
        counts = {group["key"]["label"]: group["count"] for group in groups if group["key"]}
        for label in CLASSES:
            print(f"{label}: {counts.get(label, 0)} cells")
        scores = ws.score_summary(layer=CELLS, classes=CLASSIFY, bins=len(CLASSES))
        print(f"cells: {scores['cells']}")
        print(f"positive: {scores['positive']}")
        if "positivity" in scores:
            print(f"positivity: {scores['positivity']:.1%}")
            print(f"h_score: {scores['hScore']:.1f}")
            print(f"allred: {scores['allred']:g}")
        if args.tissue_distance:
            # Cells per tissue region through the parent edges, which cells.csv does not carry.
            regions = ws.summarise(layer=CELLS, group_by="parent", include_ungrouped=False)["groups"]
            group = ws.summarise(layer=CELLS, measurement="tissue.distance.um",
                                 statistics=("mean", "min"), asserted_by=RELATE,
                                 attachment=AttachmentFilter.ATTACHED_ONLY)["groups"][0]
            if not regions or group["measured"] == 0:
                print("tissue: no cells")
            else:
                print(f"tissue: {sum(r['count'] for r in regions)} cells in {len(regions)} regions, "
                      f"distance to the edge mean {group['mean']:.1f} um, "
                      f"nearest {group['min']:.1f} um")
        if args.neighbour_radius_um is not None:
            # A rule's figures are read by the stage that asserted them; ws.summary has only the
            # measurements of the stage that wrote the cells.
            group = ws.summarise(layer=CELLS, measurement="neighbours.count", statistics=("mean",),
                                 asserted_by=NEIGHBOURS)["groups"][0]
            if group["measured"] == 0:
                print("neighbours: no cells")
            else:
                print(f"neighbours: mean {group['mean']:.2f} within "
                      f"{args.neighbour_radius_um:g} um")

        os.makedirs(args.out, exist_ok=True)
        exports = [ExportSpec.geojson("cells.geojson", CELLS), ExportSpec.csv("cells.csv", CELLS),
                   ExportSpec.csv("tissue.csv", TISSUE)]
        if args.density is not None:
            exports.append(ExportSpec.raster_tiff("density.tif", DENSITY))
        ws.export(exports, args.out, slide_id=args.slide_id)
        pipeline = PipelineFile.from_workspace(ws)
        for spec in exports:
            pipeline = pipeline.add_export(spec)
        with open(os.path.join(args.out, "ihc_pipeline.json"), "w", encoding="utf-8") as f:
            f.write(pipeline.to_json())
        written = "cells.geojson, cells.csv, tissue.csv, ihc_pipeline.json"
        if args.density is not None:
            written += ", density.tif"
        print(f"wrote {args.out}/{written}")
    return scores


if __name__ == "__main__":
    main()
