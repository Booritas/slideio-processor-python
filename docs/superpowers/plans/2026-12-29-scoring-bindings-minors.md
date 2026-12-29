# Scoring-chain bindings: deferred minors Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close the minors the reviews of `2026-12-29-scoring-chain-bindings.md` deferred: refusal messages that name values and layers, two unchecked arguments, a hashable `ObjectRule`, the missing tests, and the documentation and example wording, with the pixel-size and workspace-open logic shared between the two brightfield examples.

**Architecture:** Three tasks on one branch. Task 1 changes the package (one wheel rebuild). Task 2 adds tests only. Task 3 edits documentation and moves two helpers from `ihc_scoring.py` into `nucleus_segmentation.py`, which the IHC example already imports by path.

**Tech Stack:** pybind11, Python 3.12 in the conda `processor` env (`C:/Users/Stanislav/anaconda3/envs/processor/python.exe`), pytest from `D:/Projects/slideio/sp-pytest-run`, the processor as the submodule `extern/slideio-processor` (29e9c65, unchanged).

**Spec:** `D:/Projects/slideio/slideio-processor/docs/superpowers/specs/2026-12-28-scoring-chain-design.md` §6.5, and the plan `docs/superpowers/plans/2026-12-29-scoring-chain-bindings.md` whose Global Constraints bind here too (names not ids; a bad argument gives `InvalidArgumentError` or `TypeError` naming the value, never pybind11's text; messages name the class).

## Global Constraints

- Branch `feat/scoring-bindings-minors` from `main` (cca20be). Public API is added, never renamed or reordered. The submodule pin does not move.
- Build (Git Bash, repo root): `export SLIDEIO_INSTALL_DIR=D:/Projects/slideio/slideio-processor/build/slideio-install/release; ./build.sh --python C:/Users/Stanislav/anaconda3/envs/processor/python.exe --skip-deps`, then `C:/Users/Stanislav/anaconda3/envs/processor/python.exe -m pip install --no-deps --force-reinstall --no-cache-dir dist/slideio_processor-0.1.0-cp312-cp312-win_amd64.whl`. Tests: `cd /d/Projects/slideio/sp-pytest-run && C:/Users/Stanislav/anaconda3/envs/processor/python.exe -m pytest /d/Projects/slideio/slideio-processor-python/tests -q -p no:cacheprovider` (614 passed, 1 skipped on cca20be). One build or test run at a time.
- Tests run against the installed wheel: any change under `slideio_processor/` or `src/` needs the rebuild and reinstall; `examples/` and `tests/` do not.
- Commit by explicit paths; the untracked `scripts/*_ex*.sh` are the user's and are never staged. Never push or merge.

## Review Focus

1. A refusal whose value cannot be `repr`'d (an int over 4300 digits hits Python's digit limit) still raises `InvalidArgumentError` naming the key, never `ValueError` (Task 1 `test_huge_int_refusal_names_the_key`).
2. `regions=ObjectQuery(include_in_flight=True)` is refused in Python with a message that says the selection's visibility applies, instead of being silently overridden (Task 1 `test_regions_in_flight_refused`).
3. `group_by=("regions_of", <primitive layer>)` is refused naming the layer, not its id (Task 1 `test_regions_of_primitive_layer_names_it`).
4. Running `ihc_scoring.py` on a slide without a plausible pixel size prints the same warning as `nucleus_segmentation.py`, with the reported value (Task 3, shared helper; `test_pixel_size_warning_matches` in the IHC example tests).
5. `include_ungrouped=False` is proven on data that has an ungrouped object (Task 2 `test_include_ungrouped_false_drops_the_unlabelled`).

---

### Task 1: Package changes (one rebuild)

**Files:**
- Modify: `src/aggregates.cpp` (`layerNamed` ~46, `groupByRegionsOf` call ~83), `slideio_processor/_aggregates.py` (`regions` checks ~121-127), `slideio_processor/stages.py` (`_parameter` ~68-95; `ObjectRule` ~494-520), `slideio_processor/workspace.py` (`summarise` docstring ~583).
- Test: `tests/test_summarise.py`, `tests/test_object_stages.py`.

**Interfaces:**
- Consumes: `LayerRegistry::kind(LayerId) -> LayerKind` (`extern/slideio-processor/include/slideio/processor/storage/layer_registry.hpp:125`; the semantic value's spelling is in that header); `ObjectQuery.include_in_flight`; `ObjectQuery.__hash__` (`stages.py:171` style).
- Produces: `_describe(value) -> str` in `stages.py`: `repr(value)`, or `f"a {type(value).__name__} too long to show"` when `repr` raises `ValueError`; every `_parameter` message uses it. `ObjectRule.__hash__` = `hash((self.name, tuple(sorted(self.parameters.items()))))` (list values are already stored as tuples). The library-side regions refusal reads `Workspace: layer '<name>' is not a semantic layer`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_summarise.py
def test_regions_of_primitive_layer_names_it(nuclei_workspace):
    ws.declare_primitive_layer("prim")            # whatever the existing API is; see tests/test_workspace*.py
    with pytest.raises(InvalidArgumentError, match="'prim'"):
        ws.summarise(layer="nuclei", group_by=("regions_of", "prim"))
def test_regions_in_flight_refused(regions_workspace):
    with pytest.raises(InvalidArgumentError, match="include_in_flight"):
        ws.summarise(layer="nuclei", group_by=("regions_of", "regions"), regions=ObjectQuery(include_in_flight=True))
# tests/test_object_stages.py
def test_huge_int_refusal_names_the_key():
    big = 10**5000
    for bad in (big, [big]):
        with pytest.raises(InvalidArgumentError, match="'a'") as e: ObjectRule("o", {"a": bad})
        assert "int" in str(e.value) and "ValueError" not in str(e.value)
    from fractions import Fraction
    with pytest.raises(InvalidArgumentError, match="'a'"): ObjectRule("o", {"a": Fraction(10**400)})
def test_object_rule_is_hashable():
    a = ObjectRule.score("cells", "classify", 4, "k"); b = ObjectRule.score("cells", "classify", 4, "k")
    assert a == b and hash(a) == hash(b) and len({a, b}) == 1
    assert hash(a) != hash(ObjectRule.score("cells", "classify", 2, "k"))
```

- [ ] **Step 2: Run them to verify they fail**

Run: `python -m pytest <repo>/tests/test_summarise.py <repo>/tests/test_object_stages.py -q -p no:cacheprovider -k "primitive or in_flight or huge_int or hashable"`
Expected: the id message `layer N is not semantic`; no refusal for in-flight regions; `ValueError` / `OverflowError`; `TypeError: unhashable type`.

- [ ] **Step 3: Implement** — `aggregates.cpp`: after `layerNamed` for the regions layer, check its kind and `refuse(...)` naming the layer; `_aggregates.py`: refuse `regions.include_in_flight` with `InvalidArgumentError("Workspace: regions cannot set include_in_flight: the selection's visibility applies to the regions too")`; `stages.py`: `_describe`, the scalar `numbers.Real` branch catches `OverflowError` like the list branch, `ObjectRule.__hash__`; `workspace.py:583`: "a `sum` of 0, a histogram of zero counts when `bins` is given, and no other statistics".

- [ ] **Step 4: Rebuild, install, run the whole suite** — Expected: all pass (614 + 4).

- [ ] **Step 5: Commit**

```bash
git add src/aggregates.cpp slideio_processor/_aggregates.py slideio_processor/stages.py slideio_processor/workspace.py tests/test_summarise.py tests/test_object_stages.py
git commit -m "fix(bindings): refusals name the layer and survive unprintable values; regions in flight refused; ObjectRule hashable"
```

### Task 2: Tests the reviews asked for (no rebuild)

**Files:**
- Modify: `tests/test_summarise.py` (`test_group_by_labels_of_a_stage` ~88-96), `tests/test_example_ihc_scoring.py` (~44-72).

**Interfaces:**
- Consumes: the `classified_workspace` and `regions_workspace` fixtures of `test_summarise.py`; the IHC example's printed lines (read `examples/ihc_scoring.py` ~240-262 and `run_if_needed` in `examples/nucleus_segmentation.py` for the exact formats; pin them as printed).

- [ ] **Step 1: Write the tests**

```python
# tests/test_summarise.py
def test_include_ungrouped_false_drops_the_unlabelled(nuclei_workspace):
    # a classify stage whose selection is ObjectQuery(layer="nuclei", intersecting=(0, 0, 250, 600)) labels only the x≈100 column;
    # default: one group with key None and count 6; include_ungrouped=False: no None group, the labelled groups unchanged.
    # Replace the two proving-nothing assertions at ~93-95 of test_group_by_labels_of_a_stage with a reference to this test.
def test_group_by_producer_label_and_parent(regions_workspace):
    s = ws.summarise(layer="nuclei", group_by="label");  assert s["groupBy"] == "ProducerLabel" and [g["key"] for g in s["groups"]] == [None] and s["groups"][0]["count"] == 9
    s = ws.summarise(layer="nuclei", group_by="parent"); assert s["groupBy"] == "Parent" and [g["key"] for g in s["groups"]] == [None] and s["groups"][0]["count"] == 9
def test_area_fraction_under_regions(regions_workspace):   # Workspace.create(..., pixel_size_um=1.0) as test_group_by_regions_with_density does
    s = ws.summarise(layer="nuclei", group_by=("regions_of", "regions"), measurement="area", statistics=("sum", "area_fraction"))
    for g in s["groups"]:
        if g["key"] is not None: assert g["areaFraction"] == pytest.approx(g["sum"] / g["areaSquareMicrometres"])
def test_histogram_below_and_above(nuclei_workspace):
    g = ws.summarise(layer="nuclei", measurement="centroid.x", bins=(150, 450))["groups"][0]
    assert g["histogram"] == {"edges": [150.0, 450.0], "counts": [3], "below": 3, "above": 3}
# tests/test_example_ihc_scoring.py
# test_runs_end_to_end_and_scores: positivity == pytest.approx(12 / 25); the printed class counts contain "negative: 13" (format as printed);
#   the printed slide lines contain "positivity", "h_score", "allred" (as printed).
# test_rerun_with_new_cutoffs_rescores_only: additionally assert the classify and score lines report their annotated counts (as printed, e.g. "25 objects annotated").
# new test_prints_no_scores_when_nothing_classified: --cutoffs such that... not reachable (every cell is classified); instead cover the branch with
#   a workspace where classify was declared but not run: call the example's print helper directly if it is a function; otherwise skip this item and say so in the report.
```

- [ ] **Step 2: Run them** — `python -m pytest <repo>/tests/test_summarise.py <repo>/tests/test_example_ihc_scoring.py -q -p no:cacheprovider`. Expected: all pass; a hand value the run contradicts is reported, not adjusted.

- [ ] **Step 3: Commit**

```bash
git add tests/test_summarise.py tests/test_example_ihc_scoring.py
git commit -m "test: ungrouped objects, producer-label and parent groupings, area fraction, histogram tails; the IHC example's printed output"
```

### Task 3: Documentation and the shared example helpers (no rebuild)

**Files:**
- Modify: `README.md` (~138-149 the two catalog sentences; ~482-490 the unknown-measurement sentence), `examples/nucleus_segmentation.py` (`main` ~800-840: extract two helpers), `examples/ihc_scoring.py` (~189-222: call them), `examples/ihc_scoring.md` (~183 the troubleshooting row).
- Test: `tests/test_example_ihc_scoring.py` (one test), `tests/test_example_nucleus_segmentation.py` (existing tests cover the extraction).

**Interfaces:**
- Produces, in `examples/nucleus_segmentation.py`: `resolve_pixel_size(args, scene) -> tuple[float, Optional[float]]` (the pixel size and the workspace override; prints the nucleus example's warning verbatim when the slide reports no plausible size, with the reported value as that example prints it today) and `open_or_create_workspace(args, scene, configuration, override) -> Workspace`. `main` of both examples calls them; `ihc_scoring.py` deletes its copies.

- [ ] **Step 1: Write the failing test** — `test_pixel_size_warning_matches(example, tmp_path, capsys)`: a 600 × 600 RGB PNG without a pixel size run with no `--pixel-size-um` prints the warning that `nucleus_segmentation.py` prints (assert the exact substring the nucleus example uses, read from its source), and `example.resolve_pixel_size is nucleus.resolve_pixel_size` where `nucleus` is the loaded sibling module.

- [ ] **Step 2: Run it to verify it fails**, then implement: the two helpers; the README edits (merge the two `catalog()` sentences into one; move the unknown-measurement sentence after the `regions_of` example's code block); `ihc_scoring.md:183` names the warning as the script prints it ("no plausible pixel size").

- [ ] **Step 3: Run the two example test files, then the whole suite once** — Expected: all pass.

- [ ] **Step 4: Commit**

```bash
git add README.md examples/nucleus_segmentation.py examples/ihc_scoring.py examples/ihc_scoring.md tests/test_example_ihc_scoring.py
git commit -m "docs(examples): the IHC example shares the pixel-size and workspace helpers with the nucleus example; README catalog and unknown-measurement wording"
```
