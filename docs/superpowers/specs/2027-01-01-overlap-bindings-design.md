# Layer overlap in the bindings: `ObjectRule.overlap` — design

Date 2027-01-01. Bindings follow-up to library roadmap 2.5 (`object.overlap`, library main 6b31f22).

## Intent

Expose the library's `object.overlap` rule as `ObjectRule.overlap`, so a Python pipeline can
compare a segmentation with annotations or another method, per object, and summarise the
figures with the existing aggregate queries.

## Approaches

One sensible way: a factory beside `ObjectRule.relate` in `slideio_processor/stages.py`,
with the same argument checks and the same documentation footprint. A `Workspace`-level
helper computing a summary was considered and rejected: the library records the figures as
measurements, and `Workspace.aggregate` summarises them already.

## The change

- `extern/slideio-processor` → 6b31f22 (`scripts/check_pins.py` unaffected: the nested
  SlideIO pin is unchanged).
- `ObjectRule.overlap(layer, *, label="", labelled_by="", class_measurement="class",
  prefix="overlap", minimum_iou=0.0, assign_parent=False)` → rule `object.overlap` with
  keys `layer`, `classMeasurement`, `prefix`, `minimumIoU` (float), `assignParent`, and
  `label`/`labelledBy` only when given, as `relate` emits them. Own checks: `layer` non-empty
  text; `assign_parent` a bool (TypeError otherwise); `minimum_iou` a real (bool refused),
  finite, in 0 to 1 (`ObjectRule: parameter 'minimumIoU' must be between 0 and 1, got 1.5`).
- Docstring in `relate`'s voice: the four figures `<prefix>.count`, `.iou`, `.fraction`,
  `.covered`, all recorded for every selected object; `label` alone counts the objects of
  `layer` whose own label it is; with `labelled_by`, a `threshold_classes` stage in
  `depends_on`; `layer` must be in `reads_layers` and not the selected layer; with
  `assign_parent`, an ancestor of it; `minimum_iou` zeroes `.iou` and `.fraction` and
  withholds the parent below it.
- Tests: `tests/test_catalog.py` (six rules; the descriptor's seven parameters; `to_dict`
  minimal and full; argument refusals) and `tests/test_object_stages.py` on the
  `_regions_above_nuclei` fixture (nine discs of radius 40 at (100 + 200i, 100 + 200j); three
  squares 200, 200 and 400 wide; six discs inside, three at x = 500 in none): count 1,
  fraction 1, covered 1 for the six inside and zeros for the three outside; iou ≈ disc pixel
  count / 40000 for the two small squares and / 160000 for the large one (the disc's pixel
  count read from the workspace's area measurement or computed as the sum of the inside
  discs' areas, tolerance from rasterisation); `assign_parent=True` gives `_by_parent` ==
  ([1, 1, 4], [3]); `minimum_iou=0.5` keeps count 1 and zeroes iou and fraction; the
  selection's own layer and a sibling layer with `assign_parent` are refused (StageError or
  InvalidArgumentError, the library's texts); staleness with the other layer.
- README's object-rule paragraph gains `ObjectRule.overlap`; `slideio_processor/__init__`
  needs nothing (the rule is a static factory).

## Left to the builder

Whether the iou expectation derives from the discs' recorded area or from π·40² with a
tolerance; the test names.
