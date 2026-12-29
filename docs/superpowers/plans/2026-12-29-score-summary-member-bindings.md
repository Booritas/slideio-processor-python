# Score summary member in the bindings Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `Workspace.score_summary` calls the library's new `Workspace::scoreSummary` member, so a `bins` or `class_measurement` that the named `threshold_classes` classifier does not produce is refused, and the parsed JSON carries the new `classifier` and `classMeasurement` keys.

**Architecture:** One task. The submodule pin moves to library main a118b18; `src/aggregates.cpp`'s `scoreSummary` calls `workspace->scoreSummary(...)` instead of the free function on the store, keeping the bindings' own `stageNamed` lookup so an unknown stage keeps its current message; the Python docstring and README name the new keys and refusals; tests pin both refusals and the two keys.

**Tech Stack:** pybind11, CMake via `./build.sh`, pytest.

**Spec:** library `docs/superpowers/specs/2026-12-28-scoring-chain-design.md` §6.4 as-built items 7-8 and SDS 04 (`Workspace::scoreSummary`) at a118b18; library SDS 07 §7.7a for the JSON keys.

## Global Constraints

- Branch `feat/score-summary-member` from bindings main. Use the conda `processor` env: `C:/Users/Stanislav/anaconda3/envs/processor/python.exe`. Build: `export SLIDEIO_INSTALL_DIR=D:/Projects/slideio/slideio-processor/build/slideio-install/release; ./build.sh --python C:/Users/Stanislav/anaconda3/envs/processor/python.exe --skip-deps`, then `C:/Users/Stanislav/anaconda3/envs/processor/python.exe -m pip install --no-deps --force-reinstall --no-cache-dir dist/slideio_processor-0.1.0-cp312-cp312-win_amd64.whl`. Tests run from `D:/Projects/slideio/sp-pytest-run`: `C:/Users/Stanislav/anaconda3/envs/processor/python.exe -m pytest D:/Projects/slideio/slideio-processor-python/tests -q -p no:cacheprovider`. One build or test run at a time.
- Error texts from the library pass through unchanged, prefixed by the bindings as today; the bindings' own refusals start with `Workspace: `.
- Commit by explicit paths; never stage `scripts/*_ex*.sh`; never push or merge.

## Review Focus

1. An unknown `classes` still raises the bindings' message naming the stage (`'nothere'`), not the member's "classes is not a declared stage" (`test_score_summary_refusals` row kept).
2. `bins=3` still gives the free function's "bins must be 2 or 4" because the member leaves value validity to it (row kept).
3. `bins=2` on a four-class classifier is refused naming both (new row).
4. `class_measurement="grade"` on a `threshold_classes` classifier is refused naming `"class"` (new row).
5. The parsed dict has `classifier == "classify"` and `classMeasurement == "class"` (new assertion in `test_score_summary_figures`); before the classifier ran they are present too, since the member read the stage name.

---

### Task 1: Pin a118b18 and call the member

**Files:**
- Modify: `extern/slideio-processor` (gitlink → a118b18), `src/aggregates.cpp:101-110`, `slideio_processor/workspace.py:595-605` (docstring), `README.md:507-512` (Scores bullet), `tests/test_summarise.py:234-266`.

**Interfaces:**
- Consumes: `sp::ScoreSummary sp::Workspace::scoreSummary(const ObjectQuery& cells, StageId classes, int32_t bins, int32_t positiveFrom, const char* classMeasurement, const CancellationToken& token = {})` (library `include/slideio/processor/workspace/workspace.hpp`, a118b18). Refuses `InvalidArgumentError("Workspace::scoreSummary: bins is 2 but stage \"classify\" produces 4 bins")` and `("Workspace::scoreSummary: classMeasurement is \"grade\" but stage \"classify\" asserts \"class\"")` when the classifier runs `object.threshold_classes`; other classifiers unchecked; invalid bins / empty measurement left to the free function's texts.
- Produces: no new Python API. The dict gains `classifier` (str) and `classMeasurement` (str), present whenever the library filled them (always, from this member).

- [ ] **Step 1: Pin.** `cd extern/slideio-processor && git fetch origin && git checkout a118b18 && cd ../..`; `git add extern/slideio-processor`. Confirm `git diff --cached --submodule` shows 29e9c65..a118b18.
- [ ] **Step 2: Write the failing tests** in `tests/test_summarise.py`:

```python
# in test_score_summary_figures, add:
    assert (s["classifier"], s["classMeasurement"]) == ("classify", "class")
# in test_score_summary_before_the_classifier_ran, add:
    assert s["classifier"] == "classify"
# new rows in test_score_summary_refusals' parametrize:
    (dict(bins=2), InvalidArgumentError, 'bins is 2 but stage "classify" produces 4 bins'),
    (dict(class_measurement="grade"), InvalidArgumentError, 'classMeasurement is "grade" but stage "classify" asserts "class"'),
```
   Keep every existing row, in particular `bins=3` → "bins must be 2 or 4" and `classes="nothere"` → `'nothere'`.
- [ ] **Step 3: Run them to verify they fail** — the keys are missing and `bins=2` returns a dict. Expected: 4 failures (against the old wheel; if the old wheel is not installed, skip to Step 4 and note it).
- [ ] **Step 4: Implement.** In `src/aggregates.cpp` `scoreSummary`: `workspace->scoreSummary(cells, stageNamed(*workspace, classes), bins, positiveFrom, classMeasurement.c_str())` with the GIL still released; drop `*workspace->store()` from this path (keep the include if other code uses the free function; otherwise remove `reporting/scores.hpp` only if nothing else needs it — `ScoreSummary` is still the return type, so it stays). Update the file's header comment line 2. Docstring: add "and classifier and classMeasurement, the stage and measurement read" to the returned-keys sentence, and one sentence: "A bins or class_measurement that a threshold_classes classifier does not produce is refused." README Scores bullet: same two additions. Rebuild, reinstall the wheel.
- [ ] **Step 5: Run the full suite.** Expected: all pass (625+ passed, 1 skipped).
- [ ] **Step 6: Commit**

```bash
git add extern/slideio-processor src/aggregates.cpp slideio_processor/workspace.py README.md tests/test_summarise.py
git commit -m "feat(workspace): score_summary calls Workspace::scoreSummary: classifier checked, classifier and classMeasurement in the dict; pin a118b18"
```
