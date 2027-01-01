"""Nucleus segmentation on an H&E or fluorescence whole-slide image with slideio-processor.

Runs two stages in one workspace (two more with --seeds blob, one more with --refine), all
from the library's built-in operations:

  tissue   segment.tissue_detect at a coarse level, as in tissue_detection.py
  nuclei   at full resolution, restricted to the tissue:
           brightfield (H&E):
             pixel.stain_deconvolution   hematoxylin and eosin amounts (Ruifrok and Johnston)
             pixel.gaussian_blur         light smoothing
             pixel.threshold_*           the nucleus threshold, by --threshold-method (below)
           fluorescence (the nuclear channel alone, DAPI or Hoechst):
             pixel.gaussian_blur         light smoothing
             pixel.threshold_adaptive    brighter than the mean of its neighbourhood by
                                         --nuclear-offset (the default; --threshold-method
                                         picks another)
           then, either way:
             pixel.fill_holes            pale nuclear centres filled
             pixel.morph_open            specks, thin lines and spurs removed
             pixel.remove_large_objects  brightfield only (--keep-large-areas leaves it out):
                                         stained areas wider or taller than the largest
                                         nucleus removed
             pixel.distance_transform    a peak inside each nucleus, a dip where two touch
             segment.watershed           one marker per peak, touching nuclei split at the dips
           The library runs the chain tile by tile on all cores and delivers each nucleus
           whole, also where it crosses a tile seam, identical at every tile size. The
           script sets the tile from the chain's halo (see tile_size_px), so a wide
           --max-nucleus-size-um at a fine pixel size stays within the library's memory
           ceiling.
  --refine (brightfield only): the watershed writes the primitive layer nuclei_raw, and
  nuclei   is segment.refine_objects over it: a raw nucleus at least --clump-area-factor
           (1.8) times the median raw area is a clump; its blurred hematoxylin, weighted
           by the distance to its edge (pixel.distance_weight), is flooded again from one
           marker per peak (segment.watershed), and the split is kept where the clump is
           narrow at the cut (--neck-ratio, 0.85). With --merge-distance-um (brightfield,
           with --refine) a raw nucleus at most --fragment-area-factor (0.5) times the median
           area is a fragment; two fragments at most that far apart, edge to edge, counted
           in horizontal and vertical pixel steps, whose blurred hematoxylin along the path
           between them is at least --merge-bridge-fraction (0.5) of the hematoxylin beside
           it are merged into one nucleus (equal halves of a nucleus need
           --fragment-area-factor 0.6 or more). Touching fragments have no path between them
           and are merged at every fraction.
           Every other raw nucleus passes through unchanged. The script prints
             refinement: <raw> raw -> <refined> nuclei: <r> removed, <m> merged away,
             <a> added by splits, <k> kept whole, <o> oversize
           where added = refined - (raw - removed - merged); without --merge-distance-um
           the line has no merged figure and merged is 0.
  --seeds blob takes the seeds from the stain's intensity instead of the mask's shape, in
  three stages that share the smoothed stain above: nuclei_mask (the threshold and the
  clean-up, as objects), nuclei_seeds (pixel.blob_response, then segment.local_maxima above
  --seed-floor: one pixel per seed) and nuclei (the stain inside the mask, pixel.math, flooded
  from the seeds by segment.watershed). Where each of two touching nuclei gets its own seed,
  the cut follows the intensity valley between them. Nuclei whose blob responses merge into
  one maximum stay one object, including some that --seeds distance splits: compare both on an
  overlay. Stained pixels no seed reaches are left out, and the script prints how many. At the
  edge of --roi and of the tissue it can lose nuclei that --seeds distance keeps, touching
  groups without a printed count. A pixel whose stain is exactly 0 stays out of the nucleus.

and writes:

  <out>/nuclei.geojson   the nuclei as polygons (level-0 pixel coordinates), which
                         QuPath and slideio-view can import
  <out>/nuclei.csv       one row per nucleus: area and perimeter (and micrometre values
                         when the slide reports its pixel size)
  <out>/nuclei_raw.geojson
                         (with --refine) the raw nuclei, before refinement
  <out>/nuclei_pipeline.json
                         the stages of this run and the exports as a pipeline file, to run on other
                         slides with `slideio-processor run --pipeline ... --slide ...`
                         (the pixel size is not in the file: if this script printed
                         `pixel size: <v> um (override)`, add `--pixel-size-um <v>`; the
                         tile size is not in it either, so a chain this script ran on a
                         tile below 1024 px may exceed the memory ceiling there)
  <out>/nuclei_overlay.png
                         (with --overlay and --roi, needs Pillow) the nuclei drawn over
                         the region of interest in green; with --refine the raw nuclei
                         first, in red, so a red outline left visible is one refinement
                         changed

The parameters in pixels follow from the slide's pixel size and three sizes in micrometres:
the typical nucleus diameter, the largest nucleus, and the smallest kept. segment.watershed
refuses, and so fails the whole run, any foreground no marker within maximumMarkerSpacingPx
reaches, since a tile could not decide it (with --seeds blob it drops and counts that
foreground instead). The chain is set up so that this does not happen
(see nuclei_parameters): the opening removes what would get no marker, and
pixel.remove_large_objects removes, before the distance transform, every connected area
wider or taller than the spacing, so whatever reaches the watershed is within it.

The spacing differs by mode. In brightfield mode it is --max-nucleus-size-um, so a stained
area that is not a nucleus (a fold, a keratin band, a dark artefact) is removed, and so is
a clump of touching nuclei that wide. Such an area is removed whole, with any nucleus
touching it, even at a corner: if the threshold is far too low, nuclei merge into large
areas and disappear rather than failing the run. Compare the nucleus count on an overlay
when changing it. --keep-large-areas leaves the step out, and such an area then fails the
run; with --seeds blob the part of it near a seed is written as objects and the rest dropped.
In fluorescence mode packed nuclei often touch, so the spacing is CLUMP_FACTOR (3)
times --max-nucleus-size-um: a clump up to that wide is split at its peaks, and only a
larger bright area (a fold, a long strand) is removed. A smaller non-nucleus object, a short
strand along the tissue edge for one, is kept and segmented as an object.

Two options decide how many seeds a clump of touching nuclei gets, in either mode and with
either --seeds:

  --blur-sigma-px       the smoothing before the threshold and the watershed (default 1 pixel).
                        Raise it when one nucleus is cut in two; more blur can remove small
                        or pale-rimmed nuclei. It reaches the mask, seeds and nuclei
                        stages, not the refinement stage of --refine.
  --marker-distance-um  two peaks at or below this distance are one nucleus (default 0.6
                        times the nucleus radius, rounded down to whole pixels). Raise
                        it a little when one nucleus gives two objects; lower it when
                        touching nuclei with a neck between them stay one. Raising it also
                        widens the opening, which removes nuclei narrower than about twice
                        this distance: at d pixels, those less than 2 (d + 1) + 1 pixels
                        wide.

--mode picks brightfield or fluorescence, by default from the channel count as in
tissue_detection.py: 3 channels are brightfield, any other count fluorescence (a 3-channel
fluorescence slide needs --mode fluorescence). In fluorescence mode the nuclei come from one
channel, --nuclear-channel (an index or a channel name; by default the channel named DAPI or
Hoechst). The threshold is set by --threshold-method, one of five:

  fixed        one cut-off for the slide: --threshold-value, or the mode's own spelling,
               --hematoxylin-threshold (optical density) or --nuclear-threshold (pixel
               units). Giving a value without a method selects fixed; fixed in brightfield without
               a value uses 0.3. --hematoxylin-threshold is refused in fluorescence mode (it
               used to be ignored there), --nuclear-threshold in brightfield.
  otsu         Otsu's cut-off over the slide's histogram (two classes).
  multi-otsu   Otsu with --threshold-classes (default 3) classes, cut at boundary
               --threshold-cut (default the top one, classes - 1): stroma apart from nuclei.
  percentile   the value below which --threshold-percentile (default 75) per cent of the
               pixels lie.
  adaptive     brighter (fluorescence) or denser (brightfield) than the mean of the window
               around it, by --threshold-offset in either mode. The window is as wide as the
               largest nucleus in fluorescence, twice as wide in brightfield (default
               0.2 optical density in brightfield; in fluorescence also
               spelt --nuclear-offset, by default 2% of the channel type's range: 5 for
               8-bit, 1311 for 16-bit). A local
               cut-off keeps packed nuclei apart: where cells crowd, the space between nuclei
               is often brighter than the nuclei of sparse tissue.

The default is multi-otsu in brightfield and adaptive in fluorescence. The histogram methods
(otsu, multi-otsu, percentile) count the blurred values over a fixed range: 0 to 4 optical
density for the hematoxylin plane, 0 to the channel type's maximum (8-bit and 16-bit only)
for fluorescence, 1024 bins.

No one fixed hematoxylin value fits every slide: on the 14 MoNuSeg images (1000 x 1000 crops,
0.25 um pixels) the best one ranges from 0.4 to 1.0, and the mean F1 against the annotations
is 0.46 at 1.0 and about 0.1 at 0.3. Estimating it from the slide's histogram does better:

  method                              mean F1   TCGA-AO-A0J2 (stroma-heavy)
  best fixed value per image          0.844     0.80
  percentile 75                       0.829     0.78
  otsu, 2 classes                     0.809     0.64
  multi-otsu, 3 classes, top cut      0.802     0.79
  one fixed value (1.0) for all       0.455     0.80

The methods fail in different places: 2-class Otsu cuts between background and stroma where
stroma holds much stain, 3-class Otsu over-shoots on images with little stroma, and a
percentile assumes a nuclear fraction. Check the choice on an overlay of a few regions per
staining batch. Black pixels inside the slide (scanner padding) read as dense stain; the
tissue restriction keeps the run away from them on most slides.

A full-resolution run over a whole 40x slide reads every pixel once and takes minutes; try
--roi on a small region first.

Example:
    python nucleus_segmentation.py slide.svs --workspace ws --out out \\
        --roi 2200,4500,1000,1000 --overlay
    python nucleus_segmentation.py fluorescence.qptiff --workspace ws --out out \\
        --roi 6000,6000,1000,1000 --overlay

Slide paths and the slide id end up in logs and export files; keep them in storage covered
by the deployment's HIPAA Security Rule and GDPR controls, and choose a --slide-id that is
not patient-identifying.
"""

import argparse
import math
import os
import sys
from typing import Optional

import slideio
from slideio_processor import (Configuration, ExportSpec, LayerRasterContent, ObjectQuery,
                               PipelineFile, PipelineSpec, RefineAction, StageDefinition,
                               StageStatus, Workspace)

# SlideIO has no automatic driver: pick one from the file name.
_DRIVERS = [
    (".ome.tiff", "OMETIFF"), (".ome.tif", "OMETIFF"),
    (".svs", "SVS"), (".afi", "AFI"), (".scn", "SCN"), (".czi", "CZI"), (".zvi", "ZVI"),
    (".dcm", "DCM"), (".ndpi", "NDPI"), (".vsi", "VSI"), (".qptiff", "QPTIFF"),
    (".tif", "GDAL"), (".tiff", "GDAL"), (".png", "GDAL"), (".jpg", "GDAL"), (".jpeg", "GDAL"),
]

NUCLEAR_STAINS = ("dapi", "hoechst")
TYPE_RANGE = {"uint8": 255.0, "uint16": 65535.0}
DEFAULT_OFFSET = 0.02       # of the channel type's range
TISSUE = "tissue"
NUCLEI = "nuclei"
# With --refine: the watershed's nuclei, before refinement (a primitive layer, so that every
# refined nucleus records the raw object it came from).
RAW = "nuclei_raw"
# With --merge-distance-um: the refinement's selection of raw nuclei that may be merged.
FRAGMENTS = "fragments"
# With --seeds blob: the stained areas and the one-pixel seeds the nuclei stage reads.
MASK = "nuclei_mask"
SEEDS = "nuclei_seeds"
# --refine's defaults, from the library's refinement spike (an H&E lymphoid aggregate).
DEFAULT_CLUMP_AREA_FACTOR = 1.8
DEFAULT_NECK_RATIO = 0.85
DEFAULT_MERGE_BRIDGE_FRACTION = 0.5
DEFAULT_FRAGMENT_AREA_FACTOR = 0.5
ASSUMED_PIXEL_UM = 0.25


def driver_for(path):
    lower = path.lower()
    for suffix, driver in _DRIVERS:
        if lower.endswith(suffix):
            return driver
    raise SystemExit(f"cannot tell the SlideIO driver of {path!r}; pass --driver")


def coarse_level(scene, target_downsample):
    """The finest level whose downsample is at least target_downsample, or the coarsest."""
    chosen = 0
    for index in range(scene.num_zoom_levels):
        chosen = index
        if 1.0 / scene.get_zoom_level_info(index).scale >= target_downsample:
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


def parse_roi(text):
    try:
        x, y, w, h = (int(v) for v in text.split(","))
    except ValueError:
        raise SystemExit(f"--roi must be x,y,width,height in level-0 pixels, got {text!r}") from None
    return x, y, w, h


def nuclear_channel(scene, text):
    """The index of the nuclear channel: --nuclear-channel as an index or a name, else the
    one channel whose name contains DAPI or Hoechst."""
    names = [scene.get_channel_name(i) or "" for i in range(scene.num_channels)]
    listed = ", ".join(f"{i}: {n or '(unnamed)'}" for i, n in enumerate(names))
    if text is None:
        found = [i for i, n in enumerate(names) if any(s in n.lower() for s in NUCLEAR_STAINS)]
        if len(found) != 1:
            raise SystemExit(f"cannot tell the nuclear channel ({listed}); pass --nuclear-channel")
        return found[0]
    if text.isdigit():
        if int(text) >= scene.num_channels:
            raise SystemExit(f"--nuclear-channel {text} is out of range ({listed})")
        return int(text)
    found = [i for i, n in enumerate(names) if n.lower() == text.lower()]
    if not found:
        raise SystemExit(f"no channel named {text!r} ({listed})")
    return found[0]


# The smallest tissue region kept, for a whole slide; and the cap that keeps a small
# image (a 256 px PanNuke patch, a 1000 px MoNuSeg crop) from losing all its tissue, since
# the nuclei stage reads nothing outside the tissue regions.
TISSUE_MIN_AREA_MM2 = 0.05
TISSUE_MIN_SCENE_SHARE = 0.25


def tissue_minimum_px(pixel_um, scene_width, scene_height):
    """The tissue stage's minimum region area in level-0 pixels: TISSUE_MIN_AREA_MM2, or a
    quarter of the scene when that is smaller."""
    by_area = int(TISSUE_MIN_AREA_MM2 * 1e6 / (pixel_um * pixel_um))
    return min(by_area, int(scene_width * scene_height * TISSUE_MIN_SCENE_SHARE))


def tissue_stage(level, mode, minimum_area_px):
    parameters = {"closingRadiusPx": 2, "minimumRegionAreaPx": minimum_area_px}
    if mode == "fluorescence":
        parameters["mode"] = "Fluorescence"     # the triangle cut-off of the channel maximum
    else:
        parameters["saturationThreshold"] = 0.07
    spec = PipelineSpec(analysis_level=level).add("segment.tissue_detect", **parameters)
    return StageDefinition(TISSUE, spec, writes_layers=(TISSUE,))


# Fluorescence: the widest clump of touching nuclei kept, in largest-nucleus sizes.
CLUMP_FACTOR = 3
# The default of --blur-sigma-px, the light smoothing before the threshold, and the fixed
# smoothing of the refinement stage.
BLUR_SIGMA = 1.0


def nuclei_parameters(pixel_um, args, mode="brightfield"):
    """The chain's pixel parameters, from the sizes in micrometres."""
    radius = max(2.0, args.nucleus_diameter_um / pixel_um / 2)
    largest = max(2 * radius, args.max_nucleus_size_um / pixel_um)
    # The largest object the watershed is handed. Brightfield removes everything wider than
    # one nucleus. Fluorescence keeps clumps of touching nuclei, each split at its own peaks,
    # up to CLUMP_FACTOR nuclei wide, and removes larger areas: a strand or fold that wide
    # has no peak per nucleus, and one marker could not reach all of it.
    spacing = largest * CLUMP_FACTOR if mode == "fluorescence" else largest
    # Two peaks at or below this distance are one nucleus.
    if args.marker_distance_um is not None:
        marker_distance = max(1, int(args.marker_distance_um / pixel_um))
    else:
        marker_distance = max(1, int(0.6 * radius))
    # A peak below this is a ragged edge or a thin bridge, not a nucleus.
    marker_floor = 0.3 * radius
    return {
        "radius": radius,
        "largest": largest,
        "hole_size": math.ceil(2 * radius),
        # segment.watershed's rule for a distance transform: an Ellipse of radius
        # k >= max(minimumMarkerValue, minimumMarkerDistancePx + 1) leaves only objects that
        # get a marker; the opening also drops nuclei narrower than 2k + 1.
        "opening_radius": max(math.ceil(marker_floor), marker_distance + 1),
        # Above every nucleus's peak, so the distance has no plateau inside one.
        "distance_cap": math.ceil(largest / 2) + 1,
        "marker_distance": marker_distance,
        "marker_floor": marker_floor,
        # The adaptive threshold's window: the largest nucleus.
        "window": math.ceil(largest),
        # At least the largest width or height of an object that reaches the watershed,
        # which a marker must reach; remove_large_objects removes anything larger.
        "spacing": math.ceil(spacing),
        "minimum_area": max(0, round(args.min_area_um2 / (pixel_um * pixel_um))),
    }


THRESHOLD_METHODS = ("fixed", "otsu", "multi-otsu", "percentile", "adaptive")
# The hematoxylin plane, in optical density, after the blur (which outputs Float32).
HEMATOXYLIN_RANGE = (0.0, 4.0)
HISTOGRAM_BINS = 1024
DEFAULT_HEMATOXYLIN_VALUE = 0.3     # fixed, brightfield, when no value is given
BRIGHTFIELD_ADAPTIVE_OFFSET = 0.2   # optical density
DEFAULT_CLASSES = 3
DEFAULT_PERCENTILE = 75.0


def resolve_threshold(args, mode, dtype, pixel_um=ASSUMED_PIXEL_UM):
    """The threshold step of the nuclei chain as (operation, parameters), from the method
    options. dtype is the nuclear channel's data type (fluorescence); pixel_um sizes the
    adaptive window. Refuses an inconsistent combination with SystemExit."""
    brightfield = mode == "brightfield"
    own = "--hematoxylin-threshold" if brightfield else "--nuclear-threshold"
    foreign = "--nuclear-threshold" if brightfield else "--hematoxylin-threshold"
    own_value = args.hematoxylin_threshold if brightfield else args.nuclear_threshold
    foreign_value = args.nuclear_threshold if brightfield else args.hematoxylin_threshold
    if foreign_value is not None:
        raise SystemExit(f"{foreign} applies to --mode {'fluorescence' if brightfield else 'brightfield'} "
                         f"only; use {own} or --threshold-value")
    if brightfield and args.nuclear_offset is not None:
        raise SystemExit("--nuclear-offset applies to --mode fluorescence only; "
                         "use --threshold-offset")
    if args.threshold_value is not None and own_value is not None:
        raise SystemExit(f"give --threshold-value or {own}, not both")
    value = args.threshold_value if args.threshold_value is not None else own_value
    method = args.threshold_method
    if value is not None:
        if method not in (None, "fixed"):
            raise SystemExit(f"a threshold value ({own} or --threshold-value) selects "
                             f"--threshold-method fixed, not {method}")
        method = "fixed"
    elif method is None:
        method = "multi-otsu" if brightfield else "adaptive"

    offset_given = args.threshold_offset
    if args.nuclear_offset is not None:
        if offset_given is not None:
            raise SystemExit("give --threshold-offset or --nuclear-offset, not both")
        offset_given = args.nuclear_offset
    if offset_given is not None and method != "adaptive":
        if value is not None:
            hint = f"drop the value ({own} or --threshold-value) or the offset"
        else:
            hint = "pass --threshold-method adaptive"
        raise SystemExit(f"an offset applies to --threshold-method adaptive, not {method}; {hint}")
    classes = args.threshold_classes
    if classes is not None and not 2 <= classes <= 5:
        raise SystemExit(f"--threshold-classes must be 2 to 5, got {classes}")
    if args.threshold_cut is not None:
        top = (classes if classes is not None else DEFAULT_CLASSES) - 1
        if not 1 <= args.threshold_cut <= top:
            raise SystemExit(f"--threshold-cut must be 1 to classes - 1 ({top}), "
                             f"got {args.threshold_cut}")
    pct = args.threshold_percentile
    if pct is not None and not 0 <= pct <= 100:
        raise SystemExit(f"--threshold-percentile must be 0 to 100, got {pct:g}")
    for option, given, user in (("--threshold-classes", args.threshold_classes, "multi-otsu"),
                                ("--threshold-cut", args.threshold_cut, "multi-otsu"),
                                ("--threshold-percentile", args.threshold_percentile, "percentile")):
        if given is not None and method != user:
            raise SystemExit(f"{option} applies to --threshold-method {user}, not {method}")

    if method == "fixed":
        if value is None:
            if mode == "fluorescence":
                raise SystemExit("--threshold-method fixed needs a value in fluorescence: "
                                 "pass --threshold-value")
            value = DEFAULT_HEMATOXYLIN_VALUE
        return "pixel.threshold_fixed", {"value": value, "direction": "Above"}

    if method == "adaptive":
        window = nuclei_parameters(pixel_um, args, mode)["window"]
        if mode == "brightfield":
            offset = BRIGHTFIELD_ADAPTIVE_OFFSET if offset_given is None else offset_given
            block = min((2 * window) | 1, 1025)
        else:
            if offset_given is None:
                if dtype not in TYPE_RANGE:
                    raise SystemExit(f"the nuclear channel is {dtype}: pass --threshold-offset or "
                                     f"--threshold-value in its pixel units")
                offset_given = DEFAULT_OFFSET * TYPE_RANGE[dtype]
            offset = offset_given
            block = min(window | 1, 1025)
        # threshold = window mean - offset, so a negative offset asks for a pixel brighter
        # than its surroundings. The window spans the largest nucleus (the operation takes
        # at most 1025).
        return "pixel.threshold_adaptive", {"method": "Mean", "blockSize": block,
                                            "offset": -offset, "direction": "Above"}

    # The histogram methods need a range, since the blur outputs Float32.
    if mode == "brightfield":
        low, high = HEMATOXYLIN_RANGE
    elif dtype in TYPE_RANGE:
        low, high = 0.0, TYPE_RANGE[dtype]
    else:
        raise SystemExit(f"the nuclear channel is {dtype}, with no known range: "
                         f"use --threshold-method fixed or adaptive")
    parameters = {}
    if method == "multi-otsu":
        classes = args.threshold_classes if args.threshold_classes is not None else DEFAULT_CLASSES
        cut = args.threshold_cut if args.threshold_cut is not None else classes - 1
        parameters.update(classes=classes, cut=cut)
    elif method == "percentile":
        parameters.update(percentile=args.threshold_percentile if args.threshold_percentile is not None
                          else DEFAULT_PERCENTILE)
    parameters.update(direction="Above", histogramMinimum=low, histogramMaximum=high,
                      binCount=HISTOGRAM_BINS)
    return "pixel.threshold_" + method.replace("-", "_"), parameters


def describe_threshold(operation, parameters):
    """The threshold step as one line of text."""
    name = operation.split("_", 1)[1].replace("_", "-")
    if name == "fixed":
        return f"fixed, value {parameters['value']:g}"
    if name == "multi-otsu":
        return f"multi-otsu, {parameters['classes']} classes, cut {parameters['cut']}"
    if name == "percentile":
        return f"percentile, {parameters['percentile']:g}"
    if name == "adaptive":
        return f"adaptive, offset {parameters['offset']:g}, window {parameters['blockSize']} px"
    return name


def removes_large_areas(args, mode):
    """Whether the chain holds pixel.remove_large_objects."""
    return mode == "fluorescence" or args.large_areas != "keep"


def seed_parameters(pixel_um, args, mode):
    """The seeds chain's pixel parameters (--seeds blob) and its halo. A disc of radius R
    answers most at the scale R / sqrt(2), 0.35 of its diameter; the scales run from a nucleus
    of 0.6 times --nucleus-diameter-um to one of that diameter. A larger scale would answer to
    two touching nuclei as one blob and merge their seeds."""
    p = nuclei_parameters(pixel_um, args, mode)
    sigma_min = 0.42 * p["radius"]
    sigma_max = 0.7 * p["radius"]
    return {
        "sigma_min": sigma_min,
        "sigma_max": sigma_max,
        # The two sigmas never meet: they differ by 0.28 times the radius, which is at least 2.
        "scales": 3,
        "minimum_distance": p["marker_distance"],
        "minimum_value": args.seed_floor or 0.0,
        # gaussian_blur, blob_response (its widest kernel) and local_maxima (minimumDistancePx).
        "halo": math.ceil(3 * args.blur_sigma_px) + math.ceil(3 * sigma_max) + p["marker_distance"],
    }


def mask_halo_px(pixel_um, args, mode, threshold):
    """The halo of the chain up to the cleaned-up mask, which is stage MASK's: the operation
    that ends it, segment.connected_components, has none."""
    p = nuclei_parameters(pixel_um, args, mode)
    operation, parameters = threshold
    halo = math.ceil(3 * args.blur_sigma_px)              # gaussian_blur: kernel 2 * ceil(3 sigma) + 1
    if operation == "pixel.threshold_adaptive":
        halo += parameters["blockSize"] // 2            # the others see one pixel at a time
    halo += p["hole_size"]                                # fill_holes: maximumHoleSizePx
    halo += 2 * p["opening_radius"]                       # morph_open: erosion then dilation
    if removes_large_areas(args, mode):
        halo += p["spacing"]                              # remove_large_objects: maximumObjectSizePx
    return halo


def chain_halo_px(pixel_um, args, mode, threshold):
    """The level pixels the library adds on each side of a tile for the nuclei chain: the
    sum of its operations' halos, each as the library defines it. Keep in step with
    nuclei_stage; the library reports its own figure when a tile does not fit."""
    p = nuclei_parameters(pixel_um, args, mode)
    halo = mask_halo_px(pixel_um, args, mode, threshold)
    halo += p["distance_cap"]                             # distance_transform: maximumDistancePx
    halo += 2 * p["spacing"] + 1                          # watershed: 2 * maximumMarkerSpacingPx + 1
    return halo


def blob_nuclei_halo_px(pixel_um, args, mode):
    """The halo of the nuclei stage with --seeds blob: gaussian_blur and watershed, whose halo
    is 4 * maximumMarkerSpacingPx + 1 with unreachedForeground Drop; pixel.math has none."""
    return math.ceil(3 * args.blur_sigma_px) + 4 * nuclei_parameters(pixel_um, args, mode)["spacing"] + 1


def stage_halos(pixel_um, args, mode, threshold):
    """The halo of each full-resolution stage --seeds asks for, by stage name, in the order
    they run; the refinement stage's is refine_halo_px."""
    nuclei = RAW if args.refine else NUCLEI
    if args.seeds == "blob":
        return {MASK: mask_halo_px(pixel_um, args, mode, threshold),
                SEEDS: seed_parameters(pixel_um, args, mode)["halo"],
                nuclei: blob_nuclei_halo_px(pixel_um, args, mode)}
    return {nuclei: chain_halo_px(pixel_um, args, mode, threshold)}


# The library grows each tile by the chain's halo and checks one grown tile's buffers and
# working set against its memory ceiling, 2 GiB by default; segment.watershed's working set,
# 288 bytes per grown pixel, dominates, and a chain whose spacing is hundreds of pixels (a
# wide --max-nucleus-size-um at a fine pixel size) exceeds the ceiling on a 1000 px tile.
# The tile is chosen so the grown side stays within MAX_CONTEXT_PX (2048 px, 1.4 GB at
# 332 bytes per pixel), between MIN_TILE_PX and MAX_TILE_PX. A halo too wide for that is left
# to the library's check, whose message names the sizes.
MAX_CONTEXT_PX = 2048
MAX_TILE_PX = 1024
MIN_TILE_PX = 256


def tile_size_px(halo, context=MAX_CONTEXT_PX):
    """The side of the tiles a stage runs on, for a chain halo of halo pixels, keeping the
    grown tile within context pixels a side."""
    return max(MIN_TILE_PX, min(MAX_TILE_PX, context - 2 * halo))


# segment.refine_objects's working set is about 1170 bytes per grown-tile pixel (the
# library's figure, from its refusal message), so the refinement stage's grown tile stays
# within REFINE_CONTEXT_PX a side (1280 px, 1.9 GB). The workspace has one tile size: with
# --refine it is the smaller of the two stages' sizes.
REFINE_CONTEXT_PX = 1280


def refine_parameters(pixel_um, args, median_area_px):
    """segment.refine_objects's pixel parameters, from the nucleus radius r and the median
    raw nucleus area. The clumps watershed's spacing is 3 r: a marker only has to reach its
    own nucleus, and the stage's halo grows by 4 times the spacing. The largest object
    refined is at least the raw chain's spacing, the widest raw object, so no clump passes
    through as oversize; a piece is at least the stage's minimum area, which would drop it."""
    p = nuclei_parameters(pixel_um, args)
    r = p["radius"]
    object_size = min(4096, max(math.ceil(6 * r), p["spacing"]))
    merge_distance = None
    if args.merge_distance_um is not None:
        # The library refuses a merge distance above the largest object refined.
        merge_distance = max(1, round(min(object_size, args.merge_distance_um / pixel_um)))
    return {
        "object_size": object_size,
        "distance": math.ceil(r),
        "marker_distance": max(1, round(0.4 * r)),
        "spacing": math.ceil(3 * r),
        "minimum_area": p["minimum_area"],
        "clump_area": args.clump_area_factor * median_area_px,
        "minimum_piece_area": max(p["minimum_area"], round(0.3 * median_area_px)),
        "merge_distance": merge_distance,
        "fragment_area": args.fragment_area_factor * median_area_px,
    }


def refine_halo_px(pixel_um, args):
    """The refinement stage's halo: the largest object plus its action chain's halo
    (distance_weight's maximumDistancePx, watershed's 4 * spacing + 1 with Drop), and with
    merging twice the merge distance and 4."""
    q = refine_parameters(pixel_um, args, 0.0)
    merging = 0 if q["merge_distance"] is None else 2 * q["merge_distance"] + 4
    return q["object_size"] + q["distance"] + 4 * q["spacing"] + 1 + merging


def chain_head(roi, mode, channel, sigma):
    """The start of every full-resolution chain: the nuclear stain on plane 0, smoothed by
    sigma pixels (--blur-sigma-px)."""
    if mode == "fluorescence":
        return (PipelineSpec(channels=[channel], analysis_level=0, roi=roi)
                .add("pixel.gaussian_blur", sigma=sigma))
    return (PipelineSpec(analysis_level=0, roi=roi)
            # Two planes, hematoxylin then eosin; the chain carries both, and watershed
            # floods plane 0, the hematoxylin.
            .add("pixel.stain_deconvolution")
            .add("pixel.gaussian_blur", sigma=sigma))


def mask_chain(roi, pixel_um, args, mode, channel, threshold):
    """chain_head, the threshold and the clean-up: the mask of the stained areas."""
    p = nuclei_parameters(pixel_um, args, mode)
    side = 2 * p["opening_radius"] + 1
    operation, parameters = threshold
    spec = (chain_head(roi, mode, channel, args.blur_sigma_px)
            .add(operation, **parameters)
            .add("pixel.fill_holes", maximumHoleSizePx=p["hole_size"])
            .add("pixel.morph_open", shape="Ellipse", elementWidth=side, elementHeight=side,
                 iterations=1))
    if removes_large_areas(args, mode):
        # An area wider or taller than the spacing (a fold, a keratin band, a bright strand)
        # would get markers that cannot cover it, and fail the run (with --seeds blob, be cut
        # short); removing it keeps every
        # remaining object within the watershed's marker spacing. In brightfield that is one
        # nucleus wide, so it also removes clumps of touching nuclei; fluorescence spaces
        # wider, so clumps up to CLUMP_FACTOR nuclei wide are kept and split.
        spec = spec.add("pixel.remove_large_objects", maximumObjectSizePx=p["spacing"])
    return spec


def mask_stage(roi, pixel_um, args, mode, channel, threshold):
    """Stage MASK (--seeds blob): the stained areas as objects, touching nuclei together."""
    spec = (mask_chain(roi, pixel_um, args, mode, channel, threshold)
            .add("segment.connected_components", measurements="Area"))
    return StageDefinition(MASK, spec, writes_layers=(MASK,), restrict_to_layer=TISSUE)


def seeds_stage(roi, pixel_um, args, mode, channel):
    """Stage SEEDS (--seeds blob): a one-pixel object at each maximum of the blob response
    above --seed-floor. The nuclear stain is bright at the nuclei in both modes: hematoxylin
    as optical density, a fluorescence channel as it is."""
    q = seed_parameters(pixel_um, args, mode)
    spec = (chain_head(roi, mode, channel, args.blur_sigma_px)
            .add("pixel.blob_response", sigmaMinPx=q["sigma_min"], sigmaMaxPx=q["sigma_max"],
                 scales=q["scales"], polarity="Bright")
            .add("segment.local_maxima", minimumDistancePx=q["minimum_distance"],
                 minimumValue=q["minimum_value"]))
    return StageDefinition(SEEDS, spec, writes_layers=(SEEDS,), restrict_to_layer=TISSUE)


def nuclei_stage(roi, pixel_um, args, mode, channel=None, threshold=None, *, layer=NUCLEI,
                 measurements="Area,Perimeter", seeds="distance"):
    """threshold is the (operation, parameters) of resolve_threshold. With --refine the
    stage writes RAW instead, and records Shape too. With seeds "blob" it reads the layers
    MASK and SEEDS, and the threshold, which made the mask, is not used here."""
    p = nuclei_parameters(pixel_um, args, mode)
    rasters = {}
    if seeds == "blob":
        rasters = {"mask": (MASK, LayerRasterContent.MEMBERSHIP),
                   "seeds": (SEEDS, LayerRasterContent.OBJECT_ANCHOR)}
        spec = (chain_head(roi, mode, channel, args.blur_sigma_px)
                # The stain inside the mask, 0 outside it, which watershed takes as background.
                .add("pixel.math", operation="Multiply", operand="Auxiliary",
                     auxiliaryName="mask", outputType="Float32"))
        flood = {"markers": "AuxiliaryRaster", "auxiliaryName": "seeds", "unreachedForeground": "Drop"}
    else:
        spec = (mask_chain(roi, pixel_um, args, mode, channel, threshold)
                .add("pixel.distance_transform", maximumDistancePx=p["distance_cap"]))
        flood = {"minimumMarkerValue": p["marker_floor"]}
    spec = spec.add("segment.watershed", minimumMarkerDistancePx=p["marker_distance"],
                    maximumMarkerSpacingPx=p["spacing"], minimumAreaPx=p["minimum_area"],
                    measurements=measurements, **flood)
    # Restricted to the tissue regions: tiles outside them are never read.
    return StageDefinition(layer, spec, writes_layers=(layer,), restrict_to_layer=TISSUE,
                           reads_layers_as_raster=rasters)


def refine_stage(roi, pixel_um, args, median_area_px):
    """Stage nuclei with --refine: segment.refine_objects over the raw nuclei. A raw nucleus
    of at least --clump-area-factor times the median area is a clump: the hematoxylin under
    it, weighted by the distance to its edge, is flooded again from one marker per peak, and
    the split is kept where the clump is narrow enough at the cut (--neck-ratio). Every other
    raw nucleus passes through unchanged. With --merge-distance-um, the raw nuclei of at most
    --fragment-area-factor times the median area are fragments, merged where they lie that
    close and the stain continues between them (--merge-bridge-fraction). Touching fragments
    have no gap to test and are merged at every fraction."""
    q = refine_parameters(pixel_um, args, median_area_px)
    clumps = RefineAction("clumps", operations=[
        ("pixel.distance_weight", {"maximumDistancePx": q["distance"]}),
        ("segment.watershed", {"minimumMarkerDistancePx": q["marker_distance"],
                               "maximumMarkerSpacingPx": q["spacing"],
                               "unreachedForeground": "Drop"})],
        minimum_piece_area_px=q["minimum_piece_area"], maximum_neck_ratio=args.neck_ratio)
    actions = [clumps]
    if q["merge_distance"] is not None:
        # No operations: each merged group is kept whole.
        actions.append(RefineAction(FRAGMENTS, merge_distance_px=q["merge_distance"],
                                    minimum_bridge_intensity_fraction=args.merge_bridge_fraction))
    spec = (PipelineSpec(analysis_level=0, roi=roi)
            # The action chain receives these planes: hematoxylin (flooded) and eosin.
            .add("pixel.stain_deconvolution")
            .add("pixel.gaussian_blur", sigma=BLUR_SIGMA)     # fixed: not --blur-sigma-px
            .add("segment.refine_objects", auxiliaryName="all", maximumObjectSizePx=q["object_size"],
                 oversizeObjects="Keep", minimumAreaPx=q["minimum_area"], measurements="Area,Perimeter",
                 actions=actions))
    anchor = LayerRasterContent.OBJECT_ANCHOR
    rasters = {"all": (RAW, anchor),
               "clumps": (ObjectQuery(layer=RAW, at_least={"area": q["clump_area"]}), anchor)}
    if q["merge_distance"] is not None:
        rasters[FRAGMENTS] = (ObjectQuery(layer=RAW, at_most={"area": q["fragment_area"]}), anchor)
    return StageDefinition(NUCLEI, spec, writes_layers=(NUCLEI,), restrict_to_layer=RAW,
                           reads_layers_as_raster=rasters)


def without_stages(pipeline, keep):
    """The pipeline file with only the stages and layers named in keep: a workspace has no way
    to drop a stage, so it still holds RAW after a --refine run, and MASK and SEEDS after a
    --seeds blob run, which a run without the option does not read."""
    import json

    data = json.loads(pipeline.to_json())
    data["stages"] = [s for s in data["stages"] if s["stage"] in keep]
    data["layers"] = [layer for layer in data["layers"] if layer["name"] in keep]
    return PipelineFile.from_json(json.dumps(data))


def median_area(ws, layer):
    """The median area of the layer's objects in level pixels, 0.0 when it has none."""
    import numpy as np

    areas = [batch.measurements["area"] for batch in ws.batches(layer=layer, measurements=["area"])]
    values = np.concatenate(areas) if areas else np.empty(0)
    return float(np.median(values)) if values.size else 0.0


def print_progress(name, fraction, done, total):
    print(f"\r{name}: {fraction:6.1%} ({done}/{total} tiles)", end="", file=sys.stderr, flush=True)


def save_overlay(scene, roi, geojson_path, png_path, channel=None, max_width=2000,
                 raw_geojson_path=None):
    """Draws the outlines of the GeoJSON export over the region of interest, in green. With a
    nuclear channel, the background is that channel stretched to its 99.5th percentile, as
    grey. With raw_geojson_path (--refine), the raw nuclei are drawn first, in red: a red
    outline that stays visible is a raw nucleus refinement changed or removed."""
    import json

    import numpy as np
    from PIL import Image, ImageDraw

    x0, y0, w, _ = roi
    scale = min(1.0, max_width / w)
    size = (int(w * scale), 0)
    if channel is None:
        image = Image.fromarray(scene.read_block(roi, size=size)).convert("RGB")
    else:
        grey = scene.read_block(roi, size=size, channel_indices=[channel]).astype(np.float64)
        top = np.percentile(grey, 99.5)
        if top <= 0:
            top = max(grey.max(), 1.0)
        image = Image.fromarray((np.clip(grey / top, 0, 1) * 255).astype(np.uint8)).convert("RGB")
    draw = ImageDraw.Draw(image)
    layers = [(raw_geojson_path, (255, 0, 0))] if raw_geojson_path is not None else []
    for path, colour in layers + [(geojson_path, (0, 255, 0))]:
        with open(path, encoding="utf-8") as f:
            features = json.load(f)["features"]
        for feature in features:
            geometry = feature["geometry"]
            polygons = (geometry["coordinates"] if geometry["type"] == "MultiPolygon"
                        else [geometry["coordinates"]])
            for polygon in polygons:
                points = [((px - x0) * scale, (py - y0) * scale) for px, py in polygon[0]]
                draw.line(points + points[:1], fill=colour, width=1)
    image.save(png_path)


def _clump_area_factor(text):
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number: {text!r}") from None
    if not math.isfinite(value) or value <= 1:
        raise argparse.ArgumentTypeError(f"must be a finite number above 1, got {text}")
    return value


def _neck_ratio(text):
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number: {text!r}") from None
    if not 0 <= value <= 1:      # NaN fails both comparisons
        raise argparse.ArgumentTypeError(f"must be from 0 to 1, got {text}")
    return value


def _merge_bridge_fraction(text):
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number: {text!r}") from None
    if not 0 <= value <= 1:      # NaN fails both comparisons
        raise argparse.ArgumentTypeError(f"must be from 0 to 1, got {text}")
    return value


def _seed_floor(text):
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number: {text!r}") from None
    if not math.isfinite(value):
        raise argparse.ArgumentTypeError(f"must be a finite number, got {text}")
    return value


def _positive_float(name):
    """A type for the option name that takes a finite number above 0."""
    def convert(text):
        try:
            value = float(text)
        except ValueError:
            raise argparse.ArgumentTypeError(f"not a number: {text!r}") from None
        if not math.isfinite(value):
            raise argparse.ArgumentTypeError(f"must be a finite number, got {text}")
        if value <= 0:
            raise argparse.ArgumentTypeError(f"{name} must be greater than 0")
        return value
    return convert


class _Parser(argparse.ArgumentParser):
    """Refuses --seed-floor without --seeds blob or below 0, and the refinement options
    without --refine, then fills the refinement defaults."""

    def parse_args(self, args=None, namespace=None):
        parsed = super().parse_args(args, namespace)
        if parsed.seed_floor is not None:
            if parsed.seeds != "blob":
                self.error("--seed-floor needs --seeds blob")
            if parsed.seed_floor < 0:
                self.error(f"--seed-floor must not be negative, got {parsed.seed_floor:g}")
        if not parsed.refine:
            for option, value in (("--clump-area-factor", parsed.clump_area_factor),
                                  ("--neck-ratio", parsed.neck_ratio),
                                  ("--merge-distance-um", parsed.merge_distance_um),
                                  ("--merge-bridge-fraction", parsed.merge_bridge_fraction),
                                  ("--fragment-area-factor", parsed.fragment_area_factor)):
                if value is not None:
                    self.error(f"{option} applies only with --refine")
        if parsed.merge_distance_um is None:
            for option, value in (("--merge-bridge-fraction", parsed.merge_bridge_fraction),
                                  ("--fragment-area-factor", parsed.fragment_area_factor)):
                if value is not None:
                    self.error(f"{option} needs --merge-distance-um")
        if parsed.clump_area_factor is None:
            parsed.clump_area_factor = DEFAULT_CLUMP_AREA_FACTOR
        if parsed.neck_ratio is None:
            parsed.neck_ratio = DEFAULT_NECK_RATIO
        if parsed.merge_bridge_fraction is None:
            parsed.merge_bridge_fraction = DEFAULT_MERGE_BRIDGE_FRACTION
        if parsed.fragment_area_factor is None:
            parsed.fragment_area_factor = DEFAULT_FRAGMENT_AREA_FACTOR
        # A clump is split and a fragment merged: no raw nucleus may be both.
        if (parsed.merge_distance_um is not None
                and parsed.fragment_area_factor >= parsed.clump_area_factor):
            self.error("--fragment-area-factor must be below --clump-area-factor "
                       f"({parsed.clump_area_factor:g})")
        return parsed


def build_parser():
    parser = _Parser(description=__doc__.split("\n\n")[0])
    parser.add_argument("slide", help="H&E or fluorescence slide file")
    parser.add_argument("--driver", help="SlideIO driver (default: from the file extension)")
    parser.add_argument("--scene", type=int, default=0, help="scene index (default 0)")
    parser.add_argument("--workspace", required=True,
                        help="workspace directory; created when missing, reused when it exists")
    parser.add_argument("--out", required=True, help="output directory")
    parser.add_argument("--roi", help="x,y,width,height in level-0 pixels (default: all the tissue)")
    parser.add_argument("--pixel-size-um", type=float,
                        help="level-0 pixel width in micrometres (default: the slide's, or "
                             f"{ASSUMED_PIXEL_UM} when it reports none or one above "
                             f"{MAX_PIXEL_UM:g} um)")
    parser.add_argument("--mode", choices=("brightfield", "fluorescence"),
                        help="brightfield (H&E) or fluorescence (default: fluorescence when the "
                             "scene does not have 3 channels, else brightfield)")
    parser.add_argument("--threshold-method", choices=THRESHOLD_METHODS,
                        help="how the nucleus threshold is set: fixed (a given value), otsu, "
                             "multi-otsu (--threshold-classes, --threshold-cut), percentile "
                             "(--threshold-percentile) or adaptive (above the mean of the "
                             "window around it by --threshold-offset). Default: multi-otsu in "
                             "brightfield, adaptive in fluorescence; fixed when a value is given")
    parser.add_argument("--threshold-value", type=float,
                        help="the cut-off of --threshold-method fixed, in the scene's units "
                             "(brightfield: hematoxylin optical density)")
    parser.add_argument("--threshold-classes", type=int,
                        help=f"multi-otsu: number of classes (default {DEFAULT_CLASSES})")
    parser.add_argument("--threshold-cut", type=int,
                        help="multi-otsu: the class boundary used, 1 to classes-1 "
                             "(default: classes-1, the top one)")
    parser.add_argument("--threshold-percentile", type=float,
                        help="percentile: the percentage of the pixels below the cut-off "
                             f"(default {DEFAULT_PERCENTILE:g})")
    parser.add_argument("--threshold-offset", type=float,
                        help="adaptive: how much brighter (fluorescence) or denser (brightfield) "
                             "than the mean of its neighbourhood a nucleus pixel is (default: "
                             "0.2 optical density in brightfield, 2%% of the channel type's "
                             "range in fluorescence)")
    parser.add_argument("--hematoxylin-threshold", type=float,
                        help="brightfield only: --threshold-value for this mode, selecting "
                             "--threshold-method fixed (optical density of a nucleus pixel)")
    parser.add_argument("--nuclear-channel",
                        help="fluorescence only: the nuclear stain's channel, an index or a name "
                             "(default: the channel named DAPI or Hoechst)")
    parser.add_argument("--nuclear-threshold", type=float,
                        help="fluorescence only: --threshold-value for this mode, selecting "
                             "--threshold-method fixed (in the scene's pixel units)")
    parser.add_argument("--nuclear-offset", type=float,
                        help="fluorescence only: --threshold-offset for this mode, in the "
                             "scene's pixel units")
    parser.add_argument("--nucleus-diameter-um", type=float, default=3.0,
                        help="diameter of the smaller nuclei to find; sets the opening, which "
                             "removes narrower objects, and how close two seeds may be, "
                             "unless --marker-distance-um is given; with --seeds blob give "
                             "the typical diameter, which also sets the blob scales "
                             "(default %(default)s um)")
    parser.add_argument("--max-nucleus-size-um", type=float, default=15.0,
                        help="largest width or height of a nucleus; a larger stained area is "
                             "removed in brightfield mode; fluorescence mode keeps clumps up to "
                             "3 times this and removes larger areas (default %(default)s um)")
    large = parser.add_mutually_exclusive_group()
    large.add_argument("--remove-large-areas", dest="large_areas", action="store_const",
                       const="remove",
                       help="brightfield only: remove stained areas larger than "
                            "--max-nucleus-size-um, with nuclei touching them (the default)")
    large.add_argument("--keep-large-areas", dest="large_areas", action="store_const",
                       const="keep",
                       help="brightfield only: keep them; such an area fails the run, or with "
                            "--seeds blob is written in part, the rest dropped")
    parser.add_argument("--min-area-um2", type=float, default=5.0,
                        help="drop nuclei smaller than this (default %(default)s um^2)")
    parser.add_argument("--slide-id", default="",
                        help="id written in the exports (default none); not patient-identifying")
    parser.add_argument("--seeds", choices=("distance", "blob"), default="distance",
                        help="where the watershed's seeds come from: distance (the peaks of the "
                             "distance to the mask's edge) or blob (the peaks of the stain's blob "
                             "response, which can cut touching nuclei along the intensity valley "
                             "between them) (default %(default)s)")
    parser.add_argument("--seed-floor", type=_seed_floor,
                        help="with --seeds blob: the blob response a seed must exceed, in optical "
                             "density (brightfield) or pixel units (fluorescence); raise it to drop "
                             "seeds on weak texture (default 0)")
    parser.add_argument("--blur-sigma-px", type=_positive_float("--blur-sigma-px"), default=BLUR_SIGMA,
                        help="sigma of the smoothing before the threshold and the watershed, in "
                             "pixels (default %(default)s); raise it when one nucleus is cut in "
                             "two; more blur can remove small or pale-rimmed nuclei; "
                             "reaches the mask, seeds and nuclei stages, not the "
                             "refinement stage of --refine")
    parser.add_argument("--marker-distance-um", type=_positive_float("--marker-distance-um"),
                        help="two peaks at or below this distance are one nucleus (default "
                             "0.6 x the nucleus radius); raise it a little when one nucleus "
                             "gives two objects; lower it when touching nuclei with a neck "
                             "between them stay one; raising it also widens the opening, "
                             "which removes nuclei narrower than about twice this distance")
    parser.add_argument("--refine", action="store_true",
                        help="brightfield only: refine the watershed's nuclei with "
                             "segment.refine_objects, splitting clumps of touching nuclei")
    parser.add_argument("--clump-area-factor", type=_clump_area_factor,
                        help="with --refine: a nucleus at least this many times the median "
                             f"nucleus area is a clump to split (default {DEFAULT_CLUMP_AREA_FACTOR})")
    parser.add_argument("--neck-ratio", type=_neck_ratio,
                        help="with --refine: keep a split only where the clump is at most this "
                             "fraction as wide at the cut as its narrowest piece, 0 to 1 "
                             f"(default {DEFAULT_NECK_RATIO}; 1 accepts every split)")
    parser.add_argument("--merge-distance-um", type=_positive_float("--merge-distance-um"),
                        help="with --refine: glue raw nuclei the watershed cut apart back together "
                             "when they lie at most this far apart, edge to edge, counted in "
                             "horizontal and vertical pixel steps, and the stain continues "
                             "between them; rounded to whole pixels, at least one, and capped "
                             "at the largest object refined (default: no merging)")
    parser.add_argument("--merge-bridge-fraction", type=_merge_bridge_fraction,
                        help="with --merge-distance-um: the blurred hematoxylin along the path "
                             "between two fragments must be at least this fraction of the "
                             "hematoxylin in the fragments beside it, 0 to 1 (default "
                             f"{DEFAULT_MERGE_BRIDGE_FRACTION}; 0 merges on distance alone; "
                             "touching fragments merge at every fraction)")
    parser.add_argument("--fragment-area-factor", type=_positive_float("--fragment-area-factor"),
                        help="with --merge-distance-um: a raw nucleus at most this many times the "
                             "median nucleus area is a fragment that may be merged (default "
                             f"{DEFAULT_FRAGMENT_AREA_FACTOR}; equal halves need 0.6 or more); "
                             "must be below --clump-area-factor")
    parser.add_argument("--overlay", action="store_true",
                        help="write nuclei_overlay.png of the --roi region (needs Pillow)")
    return parser


# Twin of workspace_pixel_size and slide_own_pixel_um in tissue_detection.py: keep them in step.
def run_if_needed(ws, name):
    """Runs the stage unless it is complete and current; returns its StageRunResult, or None
    when it was up to date."""
    stage = ws.stage(name)
    if stage.status is StageStatus.COMPLETE and not stage.stale:
        print(f"stage {name}: up to date")
        return None
    result = ws.run_stage(name, progress=print_progress)
    print(file=sys.stderr)
    truncated = f", {result.truncated_objects} cut at the halo" if result.truncated_objects else ""
    annotated = (f", {result.objects_annotated} objects annotated"
                 if result.objects_annotated else "")
    dropped = f", {result.dropped_pixels} pixels dropped" if result.dropped_pixels else ""
    print(f"stage {result.name}: {result.objects_written} objects written{truncated}{annotated}{dropped}",
          flush=True)
    return result


def workspace_pixel_size(scene, pixel_um):
    """pixel_um when it differs from the pixel size the slide itself reports, else None: the
    value to pass to Workspace as pixel_size_um, so its exports use the size used here. The
    slide's own value is the level-0 width when x and y agree and it is above 0, else 0."""
    if pixel_um is None:
        return None
    x, y = scene.resolution[0] * 1e6, scene.resolution[1] * 1e6
    own = x if x > 0 and math.isclose(x, y, rel_tol=1e-6) else 0.0
    return None if math.isclose(pixel_um, own, rel_tol=1e-9) else pixel_um


def resolve_pixel_size(args, scene) -> tuple[float, Optional[float]]:
    """The level-0 pixel size in micrometres, from --pixel-size-um, the slide or, with a
    warning, ASSUMED_PIXEL_UM; and the workspace override (see workspace_pixel_size)."""
    if args.pixel_size_um is not None:
        if not math.isfinite(args.pixel_size_um) or args.pixel_size_um <= 0:
            raise SystemExit(f"--pixel-size-um must be positive and finite, got {args.pixel_size_um}")
        pixel_um = args.pixel_size_um
    else:
        pixel_um = pixel_size_um(scene)
        if pixel_um is None:
            reported = scene.resolution[0] * 1e6
            what = f"an implausible pixel size ({reported:g} um)" if reported > 0 else "no pixel size"
            print(f"the slide reports {what}: assuming {ASSUMED_PIXEL_UM} um; "
                  f"pass --pixel-size-um to set it", file=sys.stderr)
            pixel_um = ASSUMED_PIXEL_UM
    return pixel_um, workspace_pixel_size(scene, pixel_um)


def open_or_create_workspace(args, scene, configuration, override) -> Workspace:
    """Opens the --workspace directory when it holds something, else creates it."""
    if os.path.isdir(args.workspace) and os.listdir(args.workspace):
        return Workspace.open(args.workspace, slide=scene, scene=args.scene,
                              configuration=configuration, pixel_size_um=override)
    return Workspace.create(args.workspace, scene, scene=args.scene,
                            configuration=configuration, pixel_size_um=override)


def main(argv=None):
    args = build_parser().parse_args(argv)

    slide = slideio.open_slide(args.slide, args.driver or driver_for(args.slide))
    scene = slide.get_scene(args.scene)
    mode = args.mode or ("brightfield" if scene.num_channels == 3 else "fluorescence")
    channel = None
    dtype = str(scene.get_channel_data_type(0))
    if mode == "brightfield":
        if scene.num_channels != 3:
            raise SystemExit(f"colour deconvolution needs an RGB scene; this one has "
                             f"{scene.num_channels} channels: use --mode fluorescence")
        if args.nuclear_channel is not None:
            raise SystemExit("--nuclear-channel applies to --mode fluorescence only")
        print("mode: brightfield", flush=True)
    else:
        if args.refine:
            raise SystemExit("--refine applies to --mode brightfield only")
        if args.large_areas is not None:
            raise SystemExit("--remove-large-areas and --keep-large-areas apply to "
                             "--mode brightfield only")
        channel = nuclear_channel(scene, args.nuclear_channel)
        dtype = str(scene.get_channel_data_type(channel))
        print(f"mode: fluorescence, nuclear channel {channel} "
              f"({scene.get_channel_name(channel) or 'unnamed'}, {dtype})", flush=True)
    roi = parse_roi(args.roi) if args.roi else None
    if args.overlay and roi is None:
        raise SystemExit("--overlay needs --roi: a whole-slide overlay of every nucleus is not readable")

    pixel_um, override = resolve_pixel_size(args, scene)
    print(f"pixel size: {pixel_um:g} um ({'override' if override is not None else 'from the slide'})",
          flush=True)
    threshold = resolve_threshold(args, mode, dtype, pixel_um)
    print(f"threshold: {describe_threshold(*threshold)}", flush=True)
    tissue_minimum = tissue_minimum_px(pixel_um, scene.rect[2], scene.rect[3])
    raw_layer = RAW if args.refine else NUCLEI
    measurements = "Area,Perimeter,Shape" if args.refine else "Area,Perimeter"
    definitions = [tissue_stage(coarse_level(scene, 32.0), mode, tissue_minimum)]
    if args.seeds == "blob":
        definitions += [mask_stage(roi, pixel_um, args, mode, channel, threshold),
                        seeds_stage(roi, pixel_um, args, mode, channel)]
    definitions.append(nuclei_stage(roi, pixel_um, args, mode, channel, threshold, layer=raw_layer,
                                    measurements=measurements, seeds=args.seeds))
    halos = stage_halos(pixel_um, args, mode, threshold)
    # The workspace has one tile size: the one the widest halo allows.
    tile = tile_size_px(max(halos.values()))
    if args.seeds == "blob":
        halo_text = "halos: " + ", ".join(f"{name} {halo}" for name, halo in halos.items()) + " px"
    else:
        halo_text = f"chain halo {halos[raw_layer]} px"
    if args.refine:
        refine_halo = refine_halo_px(pixel_um, args)
        tile = min(tile, tile_size_px(refine_halo, REFINE_CONTEXT_PX))
        halo_text += f", refinement halo {refine_halo} px"
    print(f"tile: {tile} px ({halo_text})", flush=True)
    configuration = Configuration(tile_size=(tile, tile), tile_size_from_slide=False)

    ws = open_or_create_workspace(args, scene, configuration, override)

    with ws:
        if override is None and ws.pixel_size_overridden:
            ws.clear_pixel_size()      # an earlier run's override must not reach these exports
        for definition in definitions:
            name = definition.writes_layers[0]
            if name == RAW:
                # Primitive: every refined nucleus records the raw object it came from.
                ws.declare_primitive_layer(name)
            else:
                ws.declare_layer(name)
            # Unchanged parameters keep an earlier run; changed ones replace the stage and
            # mark it, and the stages after it, stale.
            ws.declare_stage(definition)

        for definition in definitions:
            run_if_needed(ws, definition.name)
            if definition.name == TISSUE and ws.summary(layer=TISSUE, measurements=[]).count == 0:
                print("no tissue found: the nuclei stage reads no tile outside the tissue regions; "
                      "check --mode and --pixel-size-um", file=sys.stderr, flush=True)

        if args.refine:
            # The clump bound is a multiple of the raw median, so the refinement stage is
            # declared only now; an unchanged median keeps an earlier run.
            ws.declare_layer(NUCLEI)
            ws.declare_stage(refine_stage(roi, pixel_um, args, median_area(ws, RAW)))
            result = run_if_needed(ws, NUCLEI)
            raw = ws.summary(layer=RAW, measurements=[]).count
            refined = ws.summary(layer=NUCLEI, measurements=[]).count
            if result is None:
                print(f"refinement: {raw} raw -> {refined} nuclei (up to date)")
            else:
                merging = args.merge_distance_um is not None
                merged = result.merged_objects if merging else 0
                added = refined - (raw - result.removed_objects - merged)
                merged_away = f"{merged} merged away, " if merging else ""
                print(f"refinement: {raw} raw -> {refined} nuclei: {result.removed_objects} removed, "
                      f"{merged_away}{added} added by splits, {result.kept_whole_objects} kept whole, "
                      f"{result.oversize_objects} oversize")

        # No measurement is registered until a nucleus is written, so count first.
        count = ws.summary(layer=NUCLEI, measurements=[]).count
        print(f"{count} nuclei")
        if count:
            summary = ws.summary(layer=NUCLEI, measurements=["area"])
            area = summary.measurements["area"]
            to_um2 = pixel_um * pixel_um
            print(f"area: mean {area.mean * to_um2:.1f} um^2, min {area.min * to_um2:.1f}, "
                  f"max {area.max * to_um2:.1f}")
            if roi is not None:
                print(f"density: {summary.count / (roi[2] * roi[3] * to_um2 / 1e6):,.0f} "
                      f"nuclei per mm^2 of the region")

        os.makedirs(args.out, exist_ok=True)
        exports = [ExportSpec.geojson("nuclei.geojson", NUCLEI), ExportSpec.csv("nuclei.csv", NUCLEI)]
        if args.refine:
            exports.append(ExportSpec.geojson("nuclei_raw.geojson", RAW))
        ws.export(exports, args.out, slide_id=args.slide_id)
        # The workspace may hold stages of an earlier run with other options.
        keep = {definition.name for definition in definitions} | {NUCLEI}
        pipeline = without_stages(PipelineFile.from_workspace(ws), keep)
        for spec in exports:
            pipeline = pipeline.add_export(spec)
        with open(os.path.join(args.out, "nuclei_pipeline.json"), "w", encoding="utf-8") as f:
            f.write(pipeline.to_json())
        raw_file = ", nuclei_raw.geojson" if args.refine else ""
        print(f"wrote {args.out}/nuclei.geojson, nuclei.csv{raw_file}, nuclei_pipeline.json")

    if args.overlay:
        raw_path = os.path.join(args.out, "nuclei_raw.geojson") if args.refine else None
        save_overlay(scene, roi, os.path.join(args.out, "nuclei.geojson"),
                     os.path.join(args.out, "nuclei_overlay.png"), channel,
                     raw_geojson_path=raw_path)
        print(f"wrote {args.out}/nuclei_overlay.png")


if __name__ == "__main__":
    main()
