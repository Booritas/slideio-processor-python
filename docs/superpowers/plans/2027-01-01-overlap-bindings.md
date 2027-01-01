# Overlap Bindings Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `ObjectRule.overlap` in the Python bindings, pinned to library 6b31f22, tested and documented.

**Architecture:** A static factory in `slideio_processor/stages.py` beside `relate`, emitting the library's `object.overlap` parameters; tests in the existing catalog and object-stage suites; one README paragraph.

**Tech Stack:** Python, pybind11 wheel built with `./build.sh`, pytest.

**Spec:** `docs/superpowers/specs/2027-01-01-overlap-bindings-design.md`

## Global Constraints

- Interpreter `C:/Users/Stanislav/anaconda3/envs/processor/python.exe` (`PY`). Wheel: `./build.sh --python $PY --skip-deps` then `$PY -m pip install --no-deps --force-reinstall --no-cache-dir dist/<wheel>`; tests from `D:/Projects/slideio/sp-pytest-run`: `$PY -m pytest D:/Projects/slideio/slideio-processor-python/tests -q -p no:cacheprovider` (one build or test run at a time on the host; one skip is expected: the native test helpers are not built locally).
- Parameter keys and checks exactly as the design says; refusal texts in the `ObjectRule: parameter '<key>' ...` form the other factories use.
- Commit by explicit paths; never stage `scripts/mrs_ex*.sh`, `scripts/nucs_ex*.sh`, `scripts/tissue_ex*.sh`.

## Review Focus

1. `minimum_iou=True` or `1` (bool / int): bool refused as TypeError like `maximum_distance_px=True`; int 1 accepted and emitted as float 1.0 (Task 1 test).
2. `minimum_iou=float("nan")`: refused as non-finite (Task 1 test).
3. `assign_parent=True` with a sibling layer: refused by the library at run, text surfaced (Task 2 test).
4. A disc outside every region: four zeros, not missing measurements (Task 2 test asserts the sum of `overlap.count` over the nine is 6 and the count of objects with the measurement is 9).
5. The selection's own layer named as `layer`: refused (Task 2 test).

---

### Task 1: Pin, factory, catalog tests

**Files:**
- Modify: `extern/slideio-processor` (pin 6b31f22), `slideio_processor/stages.py` (after `relate`), `tests/test_catalog.py`

- [ ] **Step 1: Pin.** `git -C extern/slideio-processor fetch -q origin && git -C extern/slideio-processor checkout -q 6b31f22`; `$PY scripts/check_pins.py` passes.
- [ ] **Step 2: Failing tests** in `tests/test_catalog.py`: `test_registered_rules_names_the_six_rules` (replacing the five-rule test: add `"object.overlap"` in name order), `test_describe_the_overlap_rule` (properties `{"layer", "label", "labelledBy", "classMeasurement", "prefix", "minimumIoU", "assignParent"}`; the entry reads layer parameter `layer` if the descriptor exposes reads), `test_overlap_rule_to_dict` (minimal: `{"name": "object.overlap", "parameters": {"layer": "annotations", "classMeasurement": "class", "prefix": "overlap", "minimumIoU": 0.0, "assignParent": False}}`; full with label/labelled_by/prefix "ov"/minimum_iou 0.5/assign_parent True; `type(parameters["minimumIoU"]) is float` for `minimum_iou=1`), refusals parametrised: `overlap("")` InvalidArgumentError "layer"; `overlap(5)` TypeError "5"; `overlap("a", assign_parent=1)` TypeError "1"; `overlap("a", minimum_iou=True)` TypeError "True"; `overlap("a", minimum_iou=1.5)` InvalidArgumentError "must be between 0 and 1, got 1.5"; `overlap("a", minimum_iou=-0.1)` likewise; `overlap("a", minimum_iou=float("nan"))` InvalidArgumentError "non-finite".
- [ ] **Step 3: Build the wheel, install, run** `-k "catalog"`: the new tests fail (no factory; five rules).
- [ ] **Step 4: Implement** the factory per the design, with its docstring.
- [ ] **Step 5: Run** `-k "catalog"`: pass.
- [ ] **Step 6: Commit** `git add extern/slideio-processor slideio_processor/stages.py tests/test_catalog.py`; `git commit -m "feat: ObjectRule.overlap; pin slideio-processor 6b31f22"`.

---

### Task 2: Behaviour tests and the README

**Files:**
- Modify: `tests/test_object_stages.py`, `README.md`

- [ ] **Step 1: Failing tests** on `_regions_above_nuclei` (a helper `_overlap(**more)` like `_relate`, stage "overlap" selecting `nuclei`, `reads_layers=("regions",)`):
  - `test_overlap_measures_the_discs`: run; `(objects_written, objects_annotated, objects_skipped) == (0, 9, 0)`; `_figure(ws, "overlap.count", "sum")["sum"] == 6`; `_figure(ws, "overlap.fraction", "sum")["sum"] == 6`; `_figure(ws, "overlap.covered", "sum")["sum"] == 6`; iou: max ≈ A/40000 and the four in the large square ≈ A/160000 where A is a disc's pixel count (take A from the discs' area measurement if the nuclei stage records one, else π·40² with rel 0.03); `_by_parent(ws) == ([], [9])` (default assign_parent False).
  - `test_overlap_assigns_the_best_match_as_parent`: `assign_parent=True` → `_by_parent(ws) == ([1, 1, 4], [3])`.
  - `test_overlap_minimum_iou_gates_the_best_figures`: `minimum_iou=0.5, assign_parent=True` → count sum 6, iou sum 0, fraction sum 0, covered sum 6, `_by_parent == ([], [9])`.
  - `test_overlap_refuses_the_selections_own_layer`: `layer="nuclei"`, `reads_layers=("nuclei",)` → raises (StageError, InvalidArgumentError) matching "is the selection's own layer".
  - `test_overlap_refuses_a_sibling_parent`: declare a sibling layer `other` (no parent) and a stage importing the same squares into it; `ObjectRule.overlap("other", assign_parent=True)` selecting `nuclei` → raises matching the library's ancestor refusal (read the text from the library's `tests/workspace/test_object_overlap.cpp` Refusals test and match a stable fragment).
  - `test_overlap_is_stale_with_the_other_layer`: as `test_relate_is_stale_with_the_regions`.
- [ ] **Step 2: Run** `-k "overlap"`: the new tests fail until the fixture details are right; then pass (the factory exists from Task 1). Note: these tests are RED only where they find a wrong expectation; record actual RED/GREEN honestly.
- [ ] **Step 3: README** paragraph after `ObjectRule.relate`'s, in its voice.
- [ ] **Step 4: Full suite** from `D:/Projects/slideio/sp-pytest-run`: all pass, one skip.
- [ ] **Step 5: Commit** `git add tests/test_object_stages.py README.md`; `git commit -m "feat: ObjectRule.overlap: behaviour tests on the relate fixture; README"`.
