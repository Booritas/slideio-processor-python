# Scoring chain in the Python bindings Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The bindings expose object stages and their two rules, the anchor predicate, aggregate summaries and score summaries, with the new run counters, and a worked IHC example scores a slide end to end.

**Architecture:** `StageDefinition` learns `selects_objects` and `object_rule`, flattened into two trailing arguments of the native `_declare_stage`; rule parameters cross as `(key, value)` pairs and become an `OperationParameters` through its typed setters. `Workspace.summarise` and `Workspace.score_summary` call two new native functions that build an `AggregateQuery` or call `scoreSummary` with the GIL released and return the library's JSON, parsed; names, never ids, cross the boundary. The example reuses `nucleus_segmentation.py`'s helpers by import-by-path.

**Tech Stack:** pybind11, Python 3.12 (`C:\Users\Stanislav\anaconda3\python.exe`, the `slideio` conda env), pytest from `D:/Projects/slideio/sp-pytest-run`, the processor as the git submodule `extern/slideio-processor`.

**Spec:** `D:/Projects/slideio/slideio-processor/docs/superpowers/specs/2026-12-28-scoring-chain-design.md`, §6.5 (bindings), with §6.1, §6.2 and §6.4 as the library behaviour behind each method; §7 "Bindings"; §9 item 4. The superseded `2026-12-11-cell-scoring-bindings.md` (library repo) gave the spellings reused here.

## Global Constraints

- Prerequisite: processor `main` 29e9c65 (plan 3 merged). Task 1 pins it; nothing here changes the library. The `slideio==2.11.1` pin stays (the nested SlideIO submodule did not move).
- Public API is added, never renamed or reordered; tuples crossing the binding boundary append fields (CLAUDE.md "Positional tuples"); dataclass field order follows.
- Every call that reaches the store, a cursor, a stage run or the catalog runs with the GIL released; Python objects are converted before and after with the GIL held (CLAUDE.md "GIL rule").
- Names, not ids: layer, stage and label names cross the boundary and an unknown name raises `InvalidArgumentError` naming it (`"no stage named '<name>'"`, as `buildQuery` does).
- Argument validation runs in Python before the native call: a bad argument gives `InvalidArgumentError` or `TypeError` naming the value (`repr`), never pybind11's overload text. Messages name the class: `StageDefinition: ...`, `ObjectRule: ...`, `Workspace: ...`.
- Measurement names and JSON keys are the library's, verbatim: `<prefix>.cells`, `.unclassified`, `.positive`, `.positivity`, `.h_score`, `.allred`; the summary dicts are the library's `toJson` parsed (SDS 03 §3.13 of the submodule): keys `measurement`, `assertedBy`, `groupBy` (`"None"`, `"ProducerLabel"`, `"LabelsOfStage"`, `"Parent"`, `"RegionsOf"`), `statistics` (enum names, `"Count"`, `"Mean"`, ...), `areaUnit`, `densityUnit`, `groups`; a group's `key` (`{"label": "<name>"}`, `{"object": {"layer": <id>, "anchor": [x, y]}}` or `null` for the ungrouped group and the one group of `None`), `count`, `measured`, `sum`, `mean`, `stdDev`, `min`, `max`, `percentiles` (`[{"p": 50.0, "value": ...}]`), `histogram` (`{"edges": [...], "counts": [...], "below": n, "above": n}`), `areaSquareMicrometres`, `densityPerSquareMillimetre`, `areaFraction`; a score summary's `bins`, `positiveFrom`, `minimumCells`, `cells`, `unclassified`, `counts`, `positive`, `positivity`, `hScore`, `allred`. Two changes, for names-not-ids: `assertedBy` carries the stage **name** given, and a key's `object.layer` carries the layer **name**.
- Allred bands are the library's: proportion 3 up to one third, 4 up to two thirds, 5 above; intensity `clamp(floor(meanBin + 0.5), 1, 3)`; H-score `Σ b·100·n_b / N` over bins 1..3; both only with 4 bins (`docs/algorithms/scoring.md` of the library).
- Build (Git Bash, from the repo root): `export SLIDEIO_INSTALL_DIR=D:/Projects/slideio/slideio-processor/build/slideio-install/release; ./build.sh --python 3.12` (Task 1; later tasks add `--skip-deps`), then `python -m pip install --no-deps --force-reinstall --no-cache-dir dist/slideio_processor-0.1.0-cp312-cp312-win_amd64.whl`. Tests: `cd /d/Projects/slideio/sp-pytest-run && python -m pytest /d/Projects/slideio/slideio-processor-python/tests -q -p no:cacheprovider` (359 tests before this plan). One build or test run at a time on the host.
- Data protection: the example's manual carries the nucleus manual's note verbatim (slide paths and the slide id reach logs and export files; keep them under the deployment's HIPAA Security Rule and GDPR controls; choose a `--slide-id` that does not identify a patient).
- Commit after every task on the feature branch by explicit paths (never `git add -A`); the untracked `scripts/*_ex*.sh` files are the user's and are never staged. Never push or merge without the user's say.

## Review Focus

1. A `StageDefinition` with `object_rule` but no `selects_objects`, or the reverse, or with a pipeline or an import beside them, is refused in Python naming the stage before any native call (Task 2 `test_object_stage_definition_rules`).
2. A rule parameter of an unsupported type (a dict, a list mixing numbers and strings, a non-finite float) is refused in Python naming the key, never passed to the library (Task 2 `test_rule_parameters_are_checked`).
3. `summarise` with a stage or layer name the workspace does not have raises `InvalidArgumentError` naming it, not a KeyError or a library id message (Task 3 `test_summarise_names_an_unknown_stage_or_layer`).
4. `score_summary` before the classifier has completed returns every cell unclassified rather than an error, so a caller can tell "not yet classified" from "negative" (Task 3 `test_score_summary_before_the_classifier_ran`).
5. A second run of the example with new cut-offs on the same workspace reruns only the classifier and the score stage, and the slide summary changes with them (Task 4 `test_rerun_with_new_cutoffs_rescores_only`).

---

### Task 1: Pin the library; counters and the rule catalog

**Files:**
- Modify: `extern/slideio-processor` (submodule pointer → 29e9c65), `src/stages.cpp` (`StageRunRow` ~213-226, `runStage`'s row filling and `py::make_tuple` ~271-273), `src/slide_run.cpp` (`toPython` 23-31), `src/python_operation.cpp` (`_catalog_names` 606-613: add `_catalog_rule_names`), `slideio_processor/workspace.py` (`StageRunResult` 65-93), `slideio_processor/run.py` (`StageResult` 61-91), `slideio_processor/operation.py` (`registered_operations` 347-349: add `registered_rules`; `catalog()`/`describe()` docstrings), `slideio_processor/__init__.py` (export `registered_rules`), `README.md` "Python operations" (one sentence: `catalog()` lists the object rules after the operations, `registered_rules()` names them, `describe("object.score")` works).
- Test: `tests/test_run_stage.py` (`_COUNTS` 568, `test_counts_are_zero_without_refinement`), `tests/test_slide_run.py` (`test_stage_result_has_the_counts` 330), `tests/test_catalog.py` (`_KEYS` 19, `test_catalog_lists_every_registered_operation_in_order` 24).

**Interfaces:**
- Consumes: `StageRunner::objectsAnnotated()`, `objectsSkipped()`; `SlideRunResult::stageObjectsAnnotated(i)`, `stageObjectsSkipped(i)`; `OperationCatalog::ruleCount()`, `ruleNameAt(i)`; `describe()`/`describeAll()` already cover rules (a rule entry has the members `name`, `kind` = `"objectRule"`, `description`, `correctnessReference`, `figuresFor`, `parameters`).
- Produces: `StageRunResult` and `StageResult` gain `objects_annotated: int` and `objects_skipped: int` as their last two fields; the native tuples grow by two trailing ints. `registered_rules() -> list[str]` (the catalog's rule names in `ruleNameAt` order); `catalog()` returns operations then rules, as the library does.

- [ ] **Step 1: Pin**

```bash
git checkout -b feat/scoring-bindings main
git -C extern/slideio-processor fetch origin main && git -C extern/slideio-processor checkout 29e9c65
git add extern/slideio-processor && git commit -m "build: pin slideio-processor to 29e9c65 (main: object.score, scoreSummary, AggregateQuery::assertedBy)"
```

- [ ] **Step 2: Write the failing tests**

```python
# tests/test_run_stage.py: add "objects_annotated", "objects_skipped" to _COUNTS (the existing test then covers them)
# tests/test_slide_run.py, test_stage_result_has_the_counts: the two fields == 0 and of type int for every stage
# tests/test_catalog.py
_RULE_KEYS = ["name", "kind", "description", "correctnessReference", "figuresFor", "parameters"]
def test_catalog_lists_every_registered_operation_in_order():
    entries = catalog()
    assert [e["name"] for e in entries] == registered_operations() + registered_rules()
    for entry in entries:
        assert list(entry) == (_RULE_KEYS if entry.get("kind") == "objectRule" else _KEYS)
        ...  # the schema checks as before
def test_registered_rules_names_the_two_rules():
    assert registered_rules() == ["object.score", "object.threshold_classes"]   # the catalog keeps rules in a map: name order
def test_describe_a_rule():
    entry = describe("object.score")
    assert entry["kind"] == "objectRule"
    assert set(entry["parameters"]["properties"]) == {"cells", "classes", "classMeasurement", "bins", "positiveFrom", "prefix", "minimumCells"}
```

- [ ] **Step 3: Run them to verify they fail**

Run: `python -m pytest <repo>/tests/test_run_stage.py <repo>/tests/test_slide_run.py <repo>/tests/test_catalog.py -q -p no:cacheprovider`
Expected: `AttributeError` on `objects_annotated`; `ImportError` on `registered_rules`.

- [ ] **Step 4: Implement, rebuild the wheel (without `--skip-deps`: the pin moved), install**

- [ ] **Step 5: Run the whole suite to verify it passes**

Run: the suite command of Global Constraints.
Expected: all pass (359 + the new ones; `test_import.py::test_one_slideio_copy` still passes).

- [ ] **Step 6: Commit**

```bash
git add src/stages.cpp src/slide_run.cpp src/python_operation.cpp slideio_processor/workspace.py slideio_processor/run.py slideio_processor/operation.py slideio_processor/__init__.py README.md tests/test_run_stage.py tests/test_slide_run.py tests/test_catalog.py
git commit -m "feat: StageRunResult and StageResult carry objects_annotated and objects_skipped; the catalog lists the object rules"
```

### Task 2: Object stages from Python

**Files:**
- Modify: `slideio_processor/stages.py` (`StageDefinition` 444-534: `pipeline` becomes `Optional[PipelineSpec] = None`, new fields; `_declare` 571-590), `slideio_processor/objects.py` (`SpatialPredicate` 26-32: `ANCHOR_INSIDE = 2`, docstring), `src/stages.cpp` (`_declare_stage` 288-327 and `declareStage`), `slideio_processor/__init__.py` (export `ObjectRule`), `README.md` "Workspaces" (a `### Object stages` subsection after `### Refining objects`: `ObjectRule`, the two constructors, `selects_objects`, the counters, `ANCHOR_INSIDE`, the label-selection limit of `SlideRun` in one sentence), `CLAUDE.md` "Workspaces and results" (one entry: object stages, how rule parameters cross, the Python-side refusals).
- Test: `tests/test_object_stages.py` (new), `tests/test_objects.py` (one predicate test).

**Interfaces:**
- Consumes: `StageDefinition::selectsObjects(const ObjectQuery&)`, `objectRule(const char*, const OperationParameters&)`; `OperationParameters::setBool/setInt/setDouble/setString/setDoubleArray/setStringArray`; `buildQuery` (`src/queries.cpp`); `SpatialPredicate::AnchorInside` (= 2); Task 1's counters.
- Produces, Python (`stages.py`):

```python
@dataclasses.dataclass(frozen=True)
class ObjectRule:
    """A rule an object stage runs over the objects it selects, by catalog name with its
    parameters (bool, int, float, str, a list of numbers or a list of strings)."""
    name: str
    parameters: Mapping[str, Any] = dataclasses.field(default_factory=dict)   # stored as a MappingProxyType copy
    @staticmethod
    def threshold_classes(measurement, cutoffs, classes, missing="skip", source="") -> "ObjectRule": ...
        # object.threshold_classes: {"measurement", "cutoffs": [floats], "classes": [strs], "missing", "source"}; source "" is left out
    @staticmethod
    def score(cells, classes, bins, prefix, *, positive_from=1, class_measurement="class", minimum_cells=1) -> "ObjectRule": ...
        # object.score: {"cells", "classes", "bins", "prefix", "positiveFrom", "classMeasurement", "minimumCells"}
    def to_dict(self) -> dict: ...
```
  `StageDefinition` gains `selects_objects: Optional[ObjectQuery] = None` and `object_rule: Optional[ObjectRule] = None` (after `label_values`). `__post_init__` refuses, with `InvalidArgumentError` naming the stage: one of the two without the other; either with `pipeline` or `imports_file`; `selects_objects` without a layer, with a `limit` or `include_in_flight` (reuse `_raster_query`'s checks, with its own message); a definition with none of pipeline, imports_file and object_rule. `ObjectRule.__post_init__` refuses, naming the key: a value that is not bool/int/float/str or a list of all numbers or all strings; a non-finite float; an int outside int64; a NUL in a string (reuse `_parameter` for scalars and number lists; add the string-list case).
- Native: `_declare_stage(..., label_values, selects_objects: Optional[tuple] (an `ObjectQuery._native()` tuple), object_rule: Optional[tuple[str, list[tuple[str, value]]]])`; with `object_rule` given, `declareStage` calls `definition.selectsObjects(buildQuery(...))` and `definition.objectRule(name, parameters)` in place of `pipeline(spec)`. Values are converted with the GIL held: `bool` → `setBool`, `int` → `setInt`, `float` → `setDouble`, `str` → `setString`, list of float → `setDoubleArray`, list of str → `setStringArray`; the Python side guarantees the kinds, so an unexpected one is an `InternalError`.
- `StageInfo.record` of an object stage contains `"selectsObjects"` and `"objectRule"` (no change; test it).

- [ ] **Step 1: Write the failing tests** (`nuclei_workspace`: nine discs of radius 40 centred on (100 + 200i, 100 + 200j); each object's anchor is its topmost vertex, so its `centroid.x` is 100, 300 or 500 and its anchor lies at y ≈ 60 + 200j)

```python
# tests/test_object_stages.py
def test_object_stage_definition_rules():
    # six refusals, each InvalidArgumentError with "score" in the message: rule without selection; selection without rule;
    # rule + pipeline; rule + imports_file; selection without layer; selection with limit=1; and no pipeline at all -> message names the stage
def test_rule_parameters_are_checked():
    # ObjectRule("object.x", {"a": {"b": 1}}) -> TypeError naming 'a'; {"a": [1, "x"]} -> TypeError; {"a": float("nan")} -> InvalidArgumentError; {"a": "x\0"} -> InvalidArgumentError
    # ObjectRule.threshold_classes("m", [1, 2], ["a", "b", "c"]).to_dict() == {"name": "object.threshold_classes",
    #     "parameters": {"measurement": "m", "cutoffs": [1.0, 2.0], "classes": ["a", "b", "c"], "missing": "skip"}}
    # ObjectRule.score("cells", "classify", 4, "ki67").to_dict()["parameters"] == {"cells": "cells", "classes": "classify", "bins": 4,
    #     "prefix": "ki67", "positiveFrom": 1, "classMeasurement": "class", "minimumCells": 1}
def test_declare_and_run_a_threshold_classes_stage(nuclei_workspace):
    rule = ObjectRule.threshold_classes("centroid.x", [200, 400], ["left", "middle", "right"])
    info = ws.declare_stage(StageDefinition("classify", selects_objects=ObjectQuery(layer="nuclei"), object_rule=rule))
    assert '"objectRule"' in info.record and '"selectsObjects"' in info.record
    assert info.dependencies == ("nuclei",)
    result = ws.run_stage("classify")
    assert (result.objects_written, result.objects_annotated, result.objects_skipped) == (0, 9, 0)
    assert ws.count(layer="nuclei", label="left") == 3 and ws.count(layer="nuclei", label="right") == 3
def test_redeclared_cutoffs_make_the_stage_stale(nuclei_workspace):
    # declare + run as above; redeclare with cutoffs [400, 500]: ws.stage("classify").stale is True; run; count("left") == 6, count("right") == 0
def test_score_stage_over_imported_regions(nuclei_workspace, tmp_path):
    # import stage "regions" (ImportKind.GEOJSON) writing layer "regions": square(0, 0, 200), square(200, 0, 200), square(0, 200, 400)
    #   (support.imports.square(x, y, size)); classify as above with cutoffs [200, 300, 400] and classes ("n", "w", "m", "s");
    # score: StageDefinition("score", selects_objects=ObjectQuery(layer="regions"), depends_on=("classify",),
    #        object_rule=ObjectRule.score("nuclei", "classify", 4, "k"))
    # run import, classify, score: the score result has objects_written 0, objects_annotated 3, objects_skipped 0;
    # ws.stage("score").dependencies == ("classify", "regions") (or the library's order: pin it); a rerun of classify makes score stale.
    # The per-region figures are read in Task 3 (test_region_scores_read_through_summarise): asserted measurements are not on ObjectRecord.
def test_unknown_rule_name_is_refused_at_the_run(nuclei_workspace):
    # ObjectRule("pixel.gaussian_blur", {"sigma": 1.0}) declares (the name resolves at the run), then run_stage raises StageError/InvalidArgumentError
    # whose message contains "pixel.gaussian_blur"
def test_pipeline_file_round_trips_an_object_stage(nuclei_workspace, tmp_path, blob_slide):
    # declare classify as in the first test; text = PipelineFile.from_workspace(ws).to_json(): '"objectRule"' in text;
    # SlideRun on a fresh workspace path with PipelineFile.from_json(text): the "classify" StageResult has objects_annotated == 9
# tests/test_objects.py
def test_anchor_inside_predicate(nuclei_workspace):
    # within = [(((0, 0), (120, 0), (120, 250), (0, 250)), False)]: ANCHOR_INSIDE counts 1 (the anchor of the disc at (100,100) is at y 60, x about 100),
    # CONTAINED_BY counts 0 (the disc reaches x 140), INTERSECTS counts 1
```

- [ ] **Step 2: Run them to verify they fail**

Run: `python -m pytest <repo>/tests/test_object_stages.py <repo>/tests/test_objects.py -q -p no:cacheprovider`
Expected: `ImportError` on `ObjectRule`; `AttributeError` on `ANCHOR_INSIDE`.

- [ ] **Step 3: Implement, rebuild (`--skip-deps`), install**

- [ ] **Step 4: Run the whole suite to verify it passes**

Expected: all pass. If a hand value in Step 1 disagrees with the run, stop and report it (the anchor positions are the likely cause); do not change the expectation silently.

- [ ] **Step 5: Commit**

```bash
git add slideio_processor/stages.py slideio_processor/objects.py slideio_processor/__init__.py src/stages.cpp README.md CLAUDE.md tests/test_object_stages.py tests/test_objects.py
git commit -m "feat(stages): object stages: a StageDefinition may select objects and run an ObjectRule; SpatialPredicate.ANCHOR_INSIDE"
```

### Task 3: `Workspace.summarise` and `Workspace.score_summary`

**Files:**
- Create: `src/aggregates.cpp` (the two native functions; registered from `module.cpp` as the other files are), `slideio_processor/_aggregates.py` (argument checking and the dict post-processing, kept out of `workspace.py`).
- Modify: `slideio_processor/workspace.py` (two methods after `summary`), `src/module.cpp` (call the new registration), `CMakeLists.txt` (the new source), `README.md` "Workspaces" (a `### Summaries and scores` subsection: `summarise` arguments and the dict shape with one example, `score_summary`, the `IntensityIntegrated` measurement kind and the names `plane.<i>.integrated` and `<compartment>.plane.<i>.integrated`), `CLAUDE.md` (one entry: the two functions, GIL, names-for-ids, where validation lives).
- Test: `tests/test_summarise.py` (new).

**Interfaces:**
- Consumes: `Workspace::aggregate(const AggregateQuery&, const CancellationToken&)`, `AggregateQuery` setters (`selection`, `measurement`, `statistic`, `percentile`, `histogram`, `groupByProducerLabel`, `groupByLabelsOf`, `groupByParent`, `groupByRegionsOf(layer, regions)`, `includeUngrouped`, `assertedBy`), `AggregateResult::toJson`; `scoreSummary(Store&, const ObjectQuery&, StageId, int32_t bins, int32_t positiveFrom, const char* classMeasurement, token)` on `*workspace.store()`; `ScoreSummary::toJson`; `buildQuery`, `stageOf`, the layer lookup of `buildQuery`; `readLibraryText`.
- Produces, Python:

```python
def summarise(self, query=None, *, measurement=None, statistics=("count",), percentiles=(), bins=None,
              group_by=None, regions=None, include_ungrouped=True, asserted_by=None, **filters) -> dict:
    """statistics: names among "count", "sum", "mean", "std_dev", "min", "max", "density", "area_fraction";
    percentiles: numbers 0..100 (adds the percentile statistic); bins: the histogram's edges, a strictly
    ascending sequence of 2 to 1024 numbers (adds the histogram statistic); group_by: None, "label",
    ("labels_of", stage), "parent" or ("regions_of", layer), with regions an ObjectQuery narrowing the
    regions (only with "regions_of"); asserted_by: a stage name, the measurement as that stage asserted it.
    Returns the library's JSON parsed; "assertedBy" carries the stage name."""
def score_summary(self, query=None, *, classes, bins, positive_from=1, class_measurement="class", **filters) -> dict:
    """The positivity, H-score and Allred figures over the cells the query selects, classified by the stage
    `classes`; the library's JSON parsed (keys bins, positiveFrom, minimumCells, cells, unclassified, counts,
    positive, positivity, hScore, allred, the last three only when there is a classified cell)."""
```
  Native: `_summarise(workspace, query: tuple, measurement: Optional[str], statistics: list[int] (Statistic values), percentiles: list[float], edges: list[float], group_kind: int (GroupBy value), group_stage: Optional[str], group_layer: Optional[str], regions: Optional[tuple], include_ungrouped: bool, asserted_by: Optional[str]) -> str` and `_score_summary(workspace, query: tuple, classes: str, bins: int, positive_from: int, class_measurement: str) -> str`. Both resolve names with the GIL held? No: name lookups read the workspace, so they run with the GIL released, as `buildQuery` is called in `_count`. Python checks before the call: `statistics` names (unknown → `InvalidArgumentError` naming it and listing the eight), `percentiles` and `bins` sequences of finite numbers (`bins` at least two, ascending; the count bound and the rest are the library's `validate()` refusals passed through), `group_by` shape, `regions` only with `"regions_of"` and an `ObjectQuery`, `bins` of `score_summary` an int, `classes` a non-empty str.
  `Statistic` values: Count 0, Sum 1, Mean 2, StdDev 3, Min 4, Max 5, Percentile 6, Histogram 7, Density 8, AreaFraction 9. `GroupBy`: None 0, ProducerLabel 1, LabelsOfStage 2, Parent 3, RegionsOf 4.

- [ ] **Step 1: Write the failing tests** (a `classified_workspace` fixture in the test file: `nuclei_workspace` plus the "classify" stage of Task 2 with cutoffs `[200, 300, 400]` and classes `("n", "w", "m", "s")`, run; and a `regions_workspace` adding the imported regions of Task 2's score test, run; `Workspace.create(..., pixel_size_um=1.0)` for the density case, made in the test)

```python
def test_count_and_moments_match_summary(nuclei_workspace):
    s = ws.summarise(layer="nuclei", measurement="area", statistics=("count", "sum", "mean", "std_dev", "min", "max"))
    assert s["groupBy"] == "None" and s["statistics"] == ["Count", "Sum", "Mean", "StdDev", "Min", "Max"] and "assertedBy" not in s
    g = s["groups"][0]; r = ws.summary(layer="nuclei", measurements=["area"]).measurements["area"]
    assert g["key"] is None and g["count"] == 9 and g["measured"] == 9
    assert g["mean"] == pytest.approx(r.mean) and g["min"] == r.min and g["max"] == r.max and g["sum"] == pytest.approx(9 * r.mean)
def test_percentiles_and_histogram(nuclei_workspace):
    g = ws.summarise(layer="nuclei", measurement="centroid.x", percentiles=(50,), bins=(0, 200, 400, 600))["groups"][0]
    assert g["percentiles"] == [{"p": 50.0, "value": 300.0}]
    assert g["histogram"] == {"edges": [0.0, 200.0, 400.0, 600.0], "counts": [3, 3, 3], "below": 0, "above": 0}
def test_group_by_labels_of_a_stage(classified_workspace):
    s = ws.summarise(layer="nuclei", group_by=("labels_of", "classify"))
    assert s["groupBy"] == "LabelsOfStage"
    assert {g["key"]["label"]: g["count"] for g in s["groups"] if g["key"] is not None} == {"n": 3, "m": 3, "s": 3}   # x 100 -> n, 300 -> m, 500 -> s
    # with include_ungrouped=False no group has key None; with the default, assert whether the library reports an empty ungrouped group and pin it
def test_group_by_regions_with_density(regions_workspace):   # Workspace.create(..., pixel_size_um=1.0); the regions of Task 2's score test, imported
    s = ws.summarise(layer="nuclei", group_by=("regions_of", "regions"), statistics=("count", "density"))
    assert s["groupBy"] == "RegionsOf" and s["areaUnit"] == "um2" and s["densityUnit"] == "per_mm2"
    regions = [g for g in s["groups"] if g["key"] is not None]; ungrouped = [g for g in s["groups"] if g["key"] is None]
    assert [g["key"]["object"]["layer"] for g in regions] == ["regions"] * 3      # the layer name, not the id
    assert sorted(g["count"] for g in regions) == [1, 1, 4]                        # (0,0)-(200,200): 1 disc; (200,0)-(400,200): 1; (0,200)-(400,600): 4
    assert all(g["densityPerSquareMillimetre"] == pytest.approx(25.0) for g in regions)   # 1 per 0.04 mm2 and 4 per 0.16 mm2
    assert [g["count"] for g in ungrouped] == [3]                                   # the three discs at x 500
def test_asserted_by_reads_the_named_stage(classified_workspace):
    s = ws.summarise(layer="nuclei", measurement="class", asserted_by="classify", statistics=("count", "sum"))
    assert s["assertedBy"] == "classify" and s["groups"][0]["measured"] == 9 and s["groups"][0]["sum"] == 15.0   # 0*3 + 2*3 + 3*3
def test_region_scores_read_through_summarise(scored_workspace):   # regions_workspace plus Task 2's classify (cutoffs [200, 300, 400]) and score stages, run
    def figure(rect, name):   # one region's asserted figure: the selection is the region whose bounding box the rectangle hits
        g = ws.summarise(layer="regions", intersecting=rect, measurement=name, asserted_by="score", statistics=("sum",))["groups"][0]
        assert g["count"] == 1 and g["measured"] == 1
        return g["sum"]
    # (0,0)-(200,200): one disc at x 100, bin 0:      cells 1, positive 0, positivity 0.0, h_score 0.0, allred 0.0
    # (200,0)-(400,200): one disc at x 300, bin 2:    cells 1, positive 1, positivity 1.0, h_score 200.0, allred 5 + 2 = 7.0
    # (0,200)-(400,600): four discs, bins {2, 0, 2, 0}: cells 4, positive 2, positivity 0.5, h_score 100.0, allred 4 + 2 = 6.0 (2 of 4 is above a third and at most two thirds)
    for rect, cells, positive, positivity, h, allred in [((50, 50, 10, 10), 1, 0, 0.0, 0.0, 0.0), ((250, 50, 10, 10), 1, 1, 1.0, 200.0, 7.0),
                                                        ((50, 250, 10, 10), 4, 2, 0.5, 100.0, 6.0)]:
        assert [figure(rect, f"k.{n}") for n in ("cells", "positive", "positivity", "h_score", "allred")] == [cells, positive, positivity, h, allred]
def test_summarise_names_an_unknown_stage_or_layer(nuclei_workspace):
    with pytest.raises(InvalidArgumentError, match="nothere"): ws.summarise(layer="nuclei", group_by=("labels_of", "nothere"))
    with pytest.raises(InvalidArgumentError, match="nothere"): ws.summarise(layer="nuclei", group_by=("regions_of", "nothere"))
    with pytest.raises(InvalidArgumentError, match="nothere"): ws.summarise(layer="nuclei", measurement="area", asserted_by="nothere")
def test_summarise_refuses_bad_arguments(nuclei_workspace):
    # statistics=("median",) -> InvalidArgumentError listing the names; bins=(1,) -> InvalidArgumentError; bins=(2, 1) -> InvalidArgumentError (the library's);
    # group_by="parent " -> InvalidArgumentError; regions=ObjectQuery() with group_by="label" -> InvalidArgumentError; measurement=None with statistics=("mean",) -> the library's refusal
def test_score_summary_figures(classified_workspace):
    s = ws.score_summary(layer="nuclei", classes="classify", bins=4)
    assert (s["cells"], s["unclassified"], s["counts"], s["positive"]) == (9, 0, [3, 0, 3, 3], 6)
    assert s["positivity"] == pytest.approx(6 / 9) and s["hScore"] == pytest.approx(1500 / 9) and s["allred"] == 7.0
    # h_score: (1*0 + 2*3 + 3*3) * 100 / 9; allred: 6 of 9 is exactly two thirds -> proportion 4; mean bin 15 / 6 = 2.5 -> floor(3.0) = 3 -> 7
    assert s["bins"] == 4 and s["positiveFrom"] == 1 and s["minimumCells"] == 1
def test_score_summary_before_the_classifier_ran(nuclei_workspace):
    # declare classify, do not run: score_summary(... classes="classify", bins=4) -> cells 0, unclassified 9, "positivity" not in the dict
def test_score_summary_refusals(classified_workspace):
    # bins=3 -> InvalidArgumentError "bins must be 2 or 4"; positive_from=4 -> "positiveFrom"; classes="nothere" -> "nothere"; class_measurement="" -> InvalidArgumentError
```

- [ ] **Step 2: Run them to verify they fail**

Run: `python -m pytest <repo>/tests/test_summarise.py -q -p no:cacheprovider`
Expected: `AttributeError: 'Workspace' object has no attribute 'summarise'`.

- [ ] **Step 3: Implement, rebuild (`--skip-deps`), install**

- [ ] **Step 4: Run the whole suite to verify it passes**

Expected: all pass. Hand values that the run contradicts are reported, not adjusted.

- [ ] **Step 5: Commit**

```bash
git add src/aggregates.cpp src/module.cpp CMakeLists.txt slideio_processor/_aggregates.py slideio_processor/workspace.py README.md CLAUDE.md tests/test_summarise.py
git commit -m "feat(workspace): summarise (aggregate queries as a dict) and score_summary (positivity, H-score, Allred over any selection)"
```

### Task 4: The IHC example

**Files:**
- Create: `examples/ihc_scoring.py`, `examples/ihc_scoring.md`.
- Modify: `README.md` "Examples" (a bullet after `nucleus_segmentation.py` with the one-line command and a link to the manual).
- Test: `tests/test_example_ihc_scoring.py` (new; the loader pattern of `test_example_nucleus_segmentation.py:8-16`).

**Interfaces:**
- Consumes: `examples/nucleus_segmentation.py` helpers imported by path (`importlib.util.spec_from_file_location` on the sibling file): `driver_for`, `coarse_level`, `pixel_size_um`, `parse_roi`, `tissue_minimum_px`, `tissue_stage`, `nuclei_stage`, `resolve_threshold`, `chain_halo_px`, `tile_size_px`, `run_if_needed`, `print_progress`, `workspace_pixel_size`; `segment.expand_cells` through `PipelineSpec.add` (keys `nuclei`, `radiusPx`, `maximumNucleusSizePx`, `targetLayer`, `measurements`); Tasks 2 and 3.
- Produces: a script with CLI `slide`, `--driver`, `--scene`, `--workspace` (required), `--out` (required), `--roi x,y,w,h`, `--pixel-size-um`, `--slide-id`, `--cutoffs a,b,c` (three DAB optical-density cut-offs, default `0.15,0.4,0.7`), `--compartment {nucleus,cytoplasm,cell}` (default `nucleus`), `--cell-radius-um` (default 3.0), `--prefix` (default `ki67`), plus the nucleus example's threshold options it forwards (`--threshold-method`, `--hematoxylin-threshold`, `--nucleus-diameter-um`; brightfield only: an RGB scene is required, else `SystemExit`).
  Layers: `declare_layer("tissue")`, `declare_layer("cells", parent="tissue")`, `declare_layer("nuclei", parent="cells")`. Stages, each through `run_if_needed`:
  1. `tissue` at `coarse_level(scene, 32.0)`, as the nucleus example.
  2. `nuclei`: the nucleus example's `nuclei_stage` with its H&E chain, except that `pixel.stain_deconvolution` gets `vectors=HDAB, stainName0="Hematoxylin", stainName1="DAB"` with `HDAB = [0.650, 0.704, 0.286, 0.268, 0.570, 0.776]` (Ruifrok and Johnston 2001); restricted to `tissue`.
  3. `cells` at level 0, restricted to `tissue`: the same deconvolution, then `segment.expand_cells` with `nuclei="nuclei"`, `radiusPx=max(1, round(cell_radius_um / pixel_um))`, `maximumNucleusSizePx=max(2, round(2 * nucleus_diameter_um / pixel_um))`, `targetLayer="cells"`, `measurements="Area,Perimeter,Centroid,BoundingBox,IntensityMean,IntensityStdDev,IntensityMin,IntensityMax,Shape,PlaneMean"` (the standard list plus `PlaneMean`, which records `<compartment>.plane.<i>.mean`); `reads_layers_as_raster={"nuclei": ("nuclei", LayerRasterContent.OBJECT_ANCHOR)}`, `writes_layers=("cells",)`.
  4. `classify`: `StageDefinition("classify", selects_objects=ObjectQuery(layer="cells"), object_rule=ObjectRule.threshold_classes(f"{compartment}.plane.1.mean", cutoffs, ["negative", "weak", "moderate", "strong"]))`.
  5. `score`: `StageDefinition("score", selects_objects=ObjectQuery(layer="tissue"), depends_on=("classify",), object_rule=ObjectRule.score("cells", "classify", 4, prefix))`.
  Then printed: the count per class from `ws.summarise(layer="cells", group_by=("labels_of", "classify"))`, and the slide's `ws.score_summary(layer="cells", classes="classify", bins=4)` as `cells`, `positive`, `positivity` (as a percentage), `h_score`, `allred`. Exports: `cells.geojson`, `cells.csv`, `tissue.csv` (the regions with their `<prefix>.*` columns), `ihc_pipeline.json` (`PipelineFile.from_workspace` plus the exports). `main(argv)` returns the score summary dict.
- The manual mirrors `nucleus_segmentation.md`'s headings: Requirements, Quick start, What the script does (the layer hierarchy, the stages, the compartments), Output, Choosing the cut-offs (calibrate per marker, scanner and protocol; the DAB optical density of `plane.1.mean`; the Allred and H-score definitions by reference to the library's `docs/algorithms/scoring.md`, with the binned-intensity caveat), Workspace and re-runs, Troubleshooting, Option reference; the data-protection note after the title, verbatim from the nucleus manual.

- [ ] **Step 1: Write the failing tests**

An `ihc_slide` fixture: 600 × 600 RGB PNG, white, a pale tissue square `(240, 190, 215)` from (50, 50) to (549, 549), 25 nuclei of radius 6 on the 5 × 5 grid of `stained_slide` (`test_example_nucleus_segmentation.py:178`): the 15 with `i + j` even blue `(70, 40, 120)`, the 10 others brown `(110, 60, 20)`.

```python
def test_runs_end_to_end_and_scores(example, ihc_slide, tmp_path):
    summary = example.main([str(ihc_slide), "--workspace", str(tmp_path / "ws"), "--out", str(tmp_path / "out"), "--pixel-size-um", "1.0"])
    assert summary["cells"] == 25 and summary["unclassified"] == 0 and summary["positive"] == 10
    assert 0 < summary["positivity"] < 1 and "hScore" in summary and "allred" in summary
    for name in ("cells.geojson", "cells.csv", "tissue.csv", "ihc_pipeline.json"): assert (tmp_path / "out" / name).exists()
def test_tissue_csv_carries_the_scores(example, ihc_slide, tmp_path):
    # after main: tissue.csv has one row whose ki67.cells == 25 and ki67.positive == 10 (column names as the export writes them: check and pin)
def test_rerun_with_new_cutoffs_rescores_only(example, ihc_slide, tmp_path):
    # main once; main again with --cutoffs 5,6,7 on the same --workspace: captured stdout says "stage tissue: up to date", "stage nuclei: up to date",
    # "stage cells: up to date"; the returned summary has positive == 0 and counts == [25, 0, 0, 0]
def test_counts_follow_the_stage(example, ihc_slide, tmp_path):
    # ws = Workspace.open(ws_path) after main: ws.summarise(layer="cells", group_by=("labels_of", "classify")) groups sum to 25 with "negative" == 15
def test_refuses_a_non_rgb_scene(example, tmp_path):
    # a single-channel PNG: SystemExit whose message mentions "RGB"
```
If the brown nuclei do not all land in a positive bin with the default cut-offs (the DAB optical density of `(110, 60, 20)` after unmixing should be well above 0.15; the blue ones well below), darken the brown fixture colour rather than the cut-off, and say so in the report.

- [ ] **Step 2: Run them to verify they fail**

Run: `python -m pytest <repo>/tests/test_example_ihc_scoring.py -q -p no:cacheprovider`
Expected: the example file is missing.

- [ ] **Step 3: Write the script and the manual** (no wheel rebuild: the example is Python only)

- [ ] **Step 4: Run the whole suite to verify it passes**

Expected: all pass. Then `python scripts/check_pins.py` (pins consistent).

- [ ] **Step 5: Commit**

```bash
git add examples/ihc_scoring.py examples/ihc_scoring.md README.md tests/test_example_ihc_scoring.py
git commit -m "feat(examples): ihc_scoring.py grows cells from nuclei, classifies them by DAB cut-offs and scores the tissue regions and the slide"
```
