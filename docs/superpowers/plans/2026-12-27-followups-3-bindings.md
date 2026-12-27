# Follow-ups plan 3: bindings (slideio-processor-python)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The bindings pin the follow-ups library, expose the two new import counters, describe a Python operation's parameters through the library's one-visit hook, follow the library's validate-before-discard rule in docs and tests, and close the deferred review minors of the phase 0 bindings plan.

**Architecture:** One task per concern on branch `feat/phase0-followups`. Native changes are small (one tuple extension, one factory override, one `call_guard` removal, one refusal); the rest is Python validation, docstrings, README and tests.

**Tech Stack:** pybind11, Python 3.12 (conda env `processor`), pytest, Pillow for test fixtures.

**Spec:** `D:/Projects/slideio/slideio-processor/docs/superpowers/specs/2026-12-27-phase0-followups-design.md`, Part C; the bindings CLAUDE.md for conventions.

## Global Constraints

- Repository `D:/Projects/slideio/slideio-processor-python`, branch `feat/phase0-followups` from `main` (f28b780 or later). Submodule `extern/slideio-processor` moves to the plan 2 commit (SHA in Task 1's dispatch).
- Precondition (design decision 4): the republished 2.11.1 SlideIO wheels are on `Booritas/slideio-dist` branch `2.11.1`; Task 1 runs `python scripts/check_pins.py --online` first and stops (BLOCKED) if it fails. `pyproject.toml` keeps `slideio==2.11.1`.
- The suite: `export SLIDEIO_INSTALL_DIR=D:/Projects/slideio/slideio-processor/build/slideio-install/release; PY=/c/Users/Stanislav/anaconda3/envs/processor/python.exe; cd /d/Projects/slideio/slideio-processor-python && $PY build_deps.py && rm -f dist/slideio_processor-0.1.0-*.whl && $PY -m pip wheel . --no-deps -w dist && $PY -m pip install --no-deps --force-reinstall --no-cache-dir dist/slideio_processor-0.1.0-*.whl; mkdir -p "$TEMP/p0f_t" && cd "$TEMP/p0f_t" && $PY -m pytest /d/Projects/slideio/slideio-processor-python/tests -q -rs`. Not installed editable: rebuild before testing. One build or suite at a time. The library install at `SLIDEIO_INSTALL_DIR` must be the plan 2 build (plan 2 ends with it installed; Task 1 checks `extern/slideio-processor` HEAD equals the library checkout's HEAD).
- Conventions (CLAUDE.md): messages `<Class>: ...` with values as `repr`; arguments validated before native calls; GIL released around library calls that can block; fields appended, never reordered; the library's JSON passed through; nothing cached.
- Expected suite result at the end: everything passes, one pre-existing skip (`tests/test_errors.py:82`).

## Review Focus

1. A `StageResult` of a run whose import stage was skipped as current: `objects_imported`, `labels_registered`, `features_skipped` are all 0 (the library reports 0 for a stage that did not run). Test in Task 2's field loop.
2. `describe()` while another thread redefines the class a thousand times: every result is one of the two declared schemas, never an exception. Task 3's test.
3. A Strict re-import whose file now has an unknown label: `StageError` mentioning "cannot run", the status stays `COMPLETE`, the objects stay. Task 4.
4. `StageDefinition(pipeline=..., label_values={7: "x"})`: refused naming `label_values` (today silently dropped at declare). Task 5.
5. `Parameter(1, choices=[1, 1])`: refused naming the key (today the schema's `enum` repeats the value). Task 5.

---

### Task 1: Pin the follow-ups library; Pillow masks import

**Files:**
- Modify: `extern/slideio-processor` (submodule), `README.md:315-319` ("Label masks" bullet), `tests/support/imports.py` (`write_label_mask` docstring), CLAUDE.md if it names the pin
- Test: `tests/test_import_stage.py`

- [ ] **Step 1: Preconditions**

Run: `python scripts/check_pins.py --online` (after moving the submodule in Step 3 it must still pass; run it before and after). Expected: exit 0. If it exits 1 after the move because the slideio-dist `2.11.1` branch is older than the nested SlideIO commit, report BLOCKED: the wheels are not republished yet.

- [ ] **Step 2: Write the failing test**

```python
def test_label_mask_written_by_pillow_defaults_imports(blob_slide, tmp_path):
    # Pillow's mode "L" TIFF carries no SamplesPerPixel tag; SlideIO reads it as one channel.
    mask = np.zeros((600, 600), dtype=np.uint8); mask[10:25, 10:30] = 7
    path = tmp_path / "mask.tif"; Image.fromarray(mask, mode="L").save(path)   # no tiffinfo
    ws = <workspace on blob_slide as the other mask tests do>
    ws.declare_stage(StageDefinition("regions", None, imports_file=(ImportKind.LABEL_MASK, str(path)), label_values={7: "Tumor"}, ...))
    result = ws.run_stage("regions")
    assert result.objects_imported == 1
```

- [ ] **Step 3: Run to verify it fails** — `StageError` naming zero channels (with the old pin).

- [ ] **Step 4: Move the submodule**

```bash
git -C extern/slideio-processor fetch origin
git -C extern/slideio-processor checkout <plan 2 SHA>
git -C extern/slideio-processor submodule update --init --recursive
git add extern/slideio-processor
```
Then the suite (wheel rebuild). Expected: the new test passes; everything else passes except Task 4's expectations, which change in this plan: if `test_strict_unknown_label_fails_naming_it` or `test_failed_reimport_discards_the_earlier_objects` fail here because the library now refuses before the discard, that is expected; mark them `xfail(strict=True, reason="plan 3 Task 4")` in this task and remove the marks in Task 4.

- [ ] **Step 5: Docs** — README "Label masks" bullet: replace the last two sentences with "A greyscale TIFF written by Pillow with its defaults, which carries no `SamplesPerPixel` tag, is read as one channel (SlideIO wheels published from 2026-12-27 on; older wheels need the tag, `tiffinfo={277: 1}`)." Update `write_label_mask`'s docstring the same way (keep writing the tag; it is harmless).

- [ ] **Step 6: Commit** — `git commit -m "pin slideio-processor <7-char SHA>: import validation, result counters, forEachParameter, level-0 restriction"`.

### Task 2: `StageResult.labels_registered` and `features_skipped`

**Files:**
- Modify: `src/slide_run.cpp:23-41` (`toPython` tuple and its comment), `slideio_processor/run.py:59-82` (`StageResult`), `README.md:322-323`
- Test: `tests/test_slide_run.py` (`test_stage_result_has_the_counts` :329, `test_import_path_stays_for_every_later_run` :354)

**Interfaces:**
- Produces: `StageResult.labels_registered: int` and `StageResult.features_skipped: int` after `objects_imported`; the native tuple gains `result.stageLabelsRegistered(i)` and `result.stageFeaturesSkipped(i)` last.

- [ ] **Step 1: Write the failing tests** — in `test_import_path_stays_for_every_later_run` (or a new `test_stage_result_reports_import_counters`): an import file with one point feature and one square whose classification a `PERMISSIVE` stage registers → `labels_registered == 1`, `features_skipped == 1`; in `test_stage_result_has_the_counts` the field loop adds `"objects_imported", "labels_registered", "features_skipped"` for the pipeline stage.
- [ ] **Step 2: Run to verify they fail** — `AttributeError`.
- [ ] **Step 3: Implement** the two fields (docstring: labels a Permissive import added; GeoJSON features without a supported geometry or, for a label mask, the truncated objects; 0 for a pipeline stage and when `ran` is False), the tuple, and the README sentence "`SlideRun`'s `StageResult` reports `objects_imported`, `labels_registered` and `features_skipped`."
- [ ] **Step 4: Suite** — green.
- [ ] **Step 5: Commit** — `feat: StageResult reports labels_registered and features_skipped`.

### Task 3: `forEachParameter` on the Python factory

**Files:**
- Modify: `src/python_operation.cpp` (`PythonOperationFactory` :356-408; add the override beside `parameterAt`)
- Test: `tests/test_catalog.py`

**Interfaces:**
- Consumes (library, plan 2): `virtual void OperationFactory::forEachParameter(void (*visit)(const ParameterDescriptor&, void*), void* context) const;`
- Produces: the override takes `snapshot()` once and visits `s->descriptors` in order; `parameterCount`/`parameterAt` stay.

- [ ] **Step 1: Write the failing test**

```python
def test_describe_is_consistent_while_the_class_is_redefined():
    # one thread redefines the class 300 times alternating two declarations
    # ({"k": 1} / {"k": 1, "m": 2.5}); the main thread calls describe(name) 300 times;
    # every result's property list is one of the two expected lists (plus version);
    # no exception. Redefine as test_redefinition_changes_the_description does.
```
It must fail (or flake) before the fix only probabilistically; to make the RED step deterministic, first assert the native hook exists: `assert "forEachParameter" in <symbol check>` is not available from Python, so instead the RED step is the plan 2 library build without the override: run the test 3 times and record whether an `InvalidArgumentError`/mixed list appears; if it never does, say so in the report and rely on the review of the override.

- [ ] **Step 2: Implement** the override (GIL rule: it touches no Python object; `snapshot()` locks `mutex_` as today).
- [ ] **Step 3: Suite** — green; the new test passes 3 runs in a row.
- [ ] **Step 4: CLAUDE.md** — under "Python operations": one sentence that the factory answers `forEachParameter` from one snapshot, so a `describe()` never mixes two declarations' parameters.
- [ ] **Step 5: Commit** — `fix: the Python factory describes its parameters from one snapshot (forEachParameter)`.

### Task 4: Import validation before the discard

**Files:**
- Modify: `slideio_processor/workspace.py:450-455` (`run_stage` docstring), `README.md:305-311` ("Failed imports" and the `STRICT` sentence)
- Test: `tests/test_import_stage.py` (:73 `test_strict_unknown_label_fails_naming_it`, :106 `test_failed_reimport_discards_the_earlier_objects`)

- [ ] **Step 1: Rewrite the tests**

```python
def test_strict_unknown_label_is_refused_before_the_run(...):   # was :73
    # StageError, "cannot run" and _UNKNOWN in str(exc); status is StageStatus.PENDING; outcome == ""; counters is None; 0 objects
def test_failed_reimport_keeps_the_earlier_objects(...):          # was :106
    # first run 1 object; truncated JSON; rerun -> StageError "cannot run"; status COMPLETE; still 1 object; counters unchanged
def test_strict_unknown_mask_label_is_refused_before_the_run(...):  # new (no mask Strict test existed)
    # label mask with label_values={7: "my-weird-class"} under STRICT -> StageError naming it; status PENDING; 0 objects
def test_cancelled_before_the_run_changes_nothing(...):            # new
    # Cancellation cancelled before run_stage on a stale import stage with 1 object -> CancelledError; status COMPLETE; 1 object
```
Remove the `xfail` marks Task 1 may have added.

- [ ] **Step 2: Run them** — they pass against the plan 2 library (the behaviour is the library's); if one fails, the library or the test is wrong: report which, with the message.
- [ ] **Step 3: Docs** — `run_stage` docstring: "An import stage reads its file instead of running a pipeline. Before anything changes, the file is checked: a file that is missing, cannot be opened or parsed, a label STRICT refuses, or a label mask of the wrong type, channels or size, raises StageError and leaves the stage's status and objects as they were; a cancellation at that point raises CancelledError with nothing changed. A failure after that (a file changed between the check and the import, unreadable mask pixels) leaves the stage StageStatus.FAILED with no objects." README "Failed imports" paragraph says the same in its voice; the `STRICT` sentence (:311) becomes "`ImportPolicy.STRICT`, the default, refuses the run on a label the vocabulary lacks".
- [ ] **Step 4: Suite** — green.
- [ ] **Step 5: Commit** — `test: imports are validated before the discard; docs follow the library`.

### Task 5: Deferred minors in code

**Files:**
- Modify: `slideio_processor/operation.py:134-142, 229-230`, `slideio_processor/stages.py:476-494` (`__post_init__`) and `:533-539` (`StageInfo` docstring), `slideio_processor/workspace.py` (`_mutation` :328-340 and its eight call sites; `StageRunResult` docstring :66-77; `roi_from_geojson` docstring :198-201; lines :281 and :331 wrapped under 100), `slideio_processor/run.py:162, 193` (one module constant `_RUN_IN_PROGRESS = "SlideRun: a run of this object is in progress"`), `src/python_operation.cpp:455-457` (`checkValue`), `src/slide_run.cpp:91-95` (drop the `call_guard`), `README.md:286-302` (relative paths)
- Test: `tests/test_operation_declaration.py`, `tests/test_stages.py`, `tests/test_slide_run.py:287`

- [ ] **Step 1: Write the failing tests**

```python
# test_operation_declaration.py, in _DECLARATION_CASES
("surrogate_key", {"m\ud800": 1}, "'m\\ud800'")             # key must be valid text
("duplicate_choices", {"m": Parameter(1, choices=[1, 1])}, "'m'")
# test_stages.py
def test_label_values_with_a_pipeline_is_refused(): StageDefinition(..., pipeline=spec, label_values={7: "x"}) -> InvalidArgumentError match "label_values"
# test_slide_run.py:287 expects the shared wording "SlideRun: a run of this object is in progress"
```

- [ ] **Step 2: Run to verify they fail**.
- [ ] **Step 3: Implement**: `_is_text(key)` for parameter keys; refuse duplicate choices ("the choices of 'm' repeat a value"); `__post_init__` refuses a non-empty `label_values` with a pipeline ("StageDefinition: label_values is accepted only with imports_file"); `checkValue` refuses an unknown key with `refuse("the stage parameter '" + key + "' is not declared")` instead of `return;` (check first that `check()` never reaches it for `version`/`targetLayer`: those are handled before; if a reserved key reaches it, keep `return` for exactly those two and say so); rename `_mutation` → `_exclusive` with the docstring saying it also guards `describe()`; the `StageInfo` docstring adds "a store of format 1 or 2 opened read-only gives "" and None for every stage"; `StageRunResult` docstring adds that the counters are 0 before a run; `roi_from_geojson` docstring adds "later polygon features are ignored"; `run()` and `import_path()` raise the shared constant; `import_path` loses `py::call_guard<py::gil_scoped_release>()` (two string copies; comment why); README: after the example, "Paths are recorded as given; a relative path resolves against the working directory of the process that runs the stage."
- [ ] **Step 4: Suite** — green.
- [ ] **Step 5: Commit** — `fix: parameter keys are text, choices unique, label_values needs imports_file; one busy message; docstrings`.

### Task 6: Deferred minors in tests

**Files:**
- Test: `tests/test_run_stage.py:96`, `tests/test_slide_run.py` (:337 rename, :369-381 messages, :394-417 busy test), `tests/test_catalog.py` (`x-unit`, LABELS with parameters), `tests/test_operation_declaration.py:74-83`

- [ ] **Step 1: Edits**
  - `test_run_stage_progress_raises`: `assert ws.stage("nuclei").status is StageStatus.CANCELLED`.
  - Rename `test_import_path_overrides_the_file_for_one_run` → `test_import_path_overrides_the_files_path`.
  - `test_import_path_bad_arguments_refused`: add a `match` per case: `"got ''"` for the empty ones, `"NUL"` for the NUL ones, leave the `TypeError` cases without.
  - Busy test: after `worker.join(60)`, `assert not worker.is_alive()` and capture the worker's result/exception through a list the target appends to; assert the run succeeded.
  - `tests/test_catalog.py`: a class with `Parameter(2.5, unit="um")` → `properties["m"]["x-unit"] == "um"`; a LABELS class with a parameter → `list(properties) == ["m", "version", "targetLayer"]`.
  - `_DECLARATION_CASES` :74-83: the nine loosely matched cases match `"'m'"`.
- [ ] **Step 2: Suite** — green.
- [ ] **Step 3: Commit** — `test: deferred review minors of the phase 0 bindings plan`.
