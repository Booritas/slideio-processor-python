"""Import stages: a stage whose objects come from a GeoJSON file or a label mask."""
import json
import os

import numpy
import pytest
from PIL import Image
from slideio_processor import (
    Cancellation,
    CancelledError,
    Configuration,
    ImportKind,
    ImportPolicy,
    RunBlocker,
    StageDefinition,
    StageError,
    StageStatus,
    Workspace,
)
from support.imports import point_feature, square, write_geojson, write_label_mask
from support.workspaces import nuclei_spec

# The vocabulary lacks it; "Tumor" and "Stroma" resolve to the standard labels.
_UNKNOWN = "my-weird-class"


@pytest.fixture
def cells_workspace(blob_slide, tmp_path):
    with Workspace.create(tmp_path / "ws", blob_slide) as ws:
        ws.declare_layer("cells")
        yield ws


def geojson_definition(path, policy=ImportPolicy.STRICT):
    return StageDefinition("import", None, writes_layers=("cells",), imports_file=(ImportKind.GEOJSON, path),
                           import_policy=policy)


def mask_definition(path, label_values={}, policy=ImportPolicy.STRICT):
    return StageDefinition("import", None, writes_layers=("cells",), imports_file=(ImportKind.LABEL_MASK, path),
                           import_policy=policy, label_values=label_values)


def test_geojson_import_runs_as_a_stage(cells_workspace, tmp_path):
    ws = cells_workspace
    path = write_geojson(tmp_path / "cells.geojson", [square(10, 10), square(50, 50, measurements={"score": 0.5}),
                                                      point_feature()])
    info = ws.declare_stage(geojson_definition(path))
    assert info.status is StageStatus.PENDING
    assert json.loads(info.record)["import"] == {"kind": "GeoJson", "path": str(path), "policy": "Strict",
                                                 "labelValues": {}}
    result = ws.run_stage("import")
    assert (result.objects_written, result.objects_imported, result.labels_registered, result.features_skipped) == (2, 2, 0, 1)
    assert result.rerun is False
    assert ws.count(layer="cells") == 2
    assert ws.stage("import").status is StageStatus.COMPLETE
    assert ws.stage("import").counters["objectsImported"] == 2
    assert ws.stage("import").counters["featuresSkipped"] == 1
    assert "score" in ws.measurement_names


def test_rerun_replaces_the_imported_objects(cells_workspace, tmp_path):
    ws = cells_workspace
    path = write_geojson(tmp_path / "cells.geojson", [square(10, 10)])
    ws.declare_stage(geojson_definition(path))
    ws.run_stage("import")
    write_geojson(path, [square(10, 10), square(30, 30), square(50, 50)])
    result = ws.run_stage("import")
    assert result.rerun is True
    assert result.objects_imported == 3
    assert ws.count(layer="cells") == 3


def test_strict_unknown_label_is_refused_before_the_run(cells_workspace, tmp_path):
    ws = cells_workspace
    path = write_geojson(tmp_path / "cells.geojson", [square(10, 10, classification=_UNKNOWN)])
    ws.declare_stage(geojson_definition(path))
    with pytest.raises(StageError, match="cannot run") as info:
        ws.run_stage("import")
    assert _UNKNOWN in str(info.value)
    stage = ws.stage("import")
    assert stage.status is StageStatus.PENDING
    assert stage.outcome == ""
    assert stage.counters is None
    assert ws.count(layer="cells") == 0


def test_permissive_registers_the_label(cells_workspace, tmp_path):
    ws = cells_workspace
    path = write_geojson(tmp_path / "cells.geojson", [square(10, 10, classification=_UNKNOWN), square(30, 30)])
    ws.declare_stage(geojson_definition(path, ImportPolicy.PERMISSIVE))
    result = ws.run_stage("import")
    assert (result.objects_imported, result.labels_registered) == (2, 1)
    assert [v["name"] for v in ws.describe()["vocabulary"] if v["origin"] == "ImportRegistered"] == [_UNKNOWN]
    assert next(ws.objects(layer="cells", label=_UNKNOWN)).label == _UNKNOWN


def test_missing_file_is_refused_and_the_status_unchanged(cells_workspace, tmp_path):
    ws = cells_workspace
    path = write_geojson(tmp_path / "cells.geojson", [square(10, 10)])
    ws.declare_stage(geojson_definition(path))
    ws.run_stage("import")
    os.remove(path)
    with pytest.raises(StageError, match="cells.geojson"):
        ws.run_stage("import")
    assert ws.stage("import").status is StageStatus.COMPLETE
    assert ws.count(layer="cells") == 1


def test_failed_reimport_keeps_the_earlier_objects(cells_workspace, tmp_path):
    ws = cells_workspace
    path = write_geojson(tmp_path / "cells.geojson", [square(10, 10)])
    ws.declare_stage(geojson_definition(path))
    ws.run_stage("import")
    assert ws.count(layer="cells") == 1
    counters = ws.stage("import").counters
    path.write_text('{"type": "FeatureCollection", "features": [', encoding="utf-8")
    with pytest.raises(StageError, match="cannot run") as info:
        ws.run_stage("import")
    assert "cells.geojson" in str(info.value)
    assert ws.stage("import").status is StageStatus.COMPLETE
    assert ws.stage("import").counters == counters
    assert ws.count(layer="cells") == 1


def test_strict_unknown_mask_label_is_refused_before_the_run(cells_workspace, tmp_path):
    ws = cells_workspace
    mask = numpy.zeros((600, 600), numpy.uint8)
    mask[10:25, 10:30] = 7
    path = write_label_mask(tmp_path / "mask.tif", mask)
    ws.declare_stage(mask_definition(path, {7: _UNKNOWN}))
    with pytest.raises(StageError, match="cannot run") as info:
        ws.run_stage("import")
    assert _UNKNOWN in str(info.value)
    stage = ws.stage("import")
    assert stage.status is StageStatus.PENDING
    assert stage.outcome == ""
    assert stage.counters is None
    assert ws.count(layer="cells") == 0


def test_cancelled_before_the_run_changes_nothing(cells_workspace, tmp_path):
    ws = cells_workspace
    path = write_geojson(tmp_path / "cells.geojson", [square(10, 10)])
    ws.declare_stage(geojson_definition(path))
    ws.run_stage("import")
    counters = ws.stage("import").counters
    write_geojson(path, [square(10, 10), square(30, 30)])   # a re-run would import two
    c = Cancellation()
    c.cancel()
    with pytest.raises(CancelledError):
        ws.run_stage("import", cancellation=c)
    assert ws.stage("import").status is StageStatus.COMPLETE
    assert ws.stage("import").counters == counters
    assert ws.count(layer="cells") == 1


def test_cancelled_import_leaves_nothing_and_cancelled(blob_slide, tmp_path):
    # Two objects a batch, as the library's test: the first progress report follows a
    # committed batch, and the cancellation it raises must still leave nothing.
    path = write_geojson(tmp_path / "cells.geojson", [square(10 + 50 * i, 10) for i in range(9)])
    c = Cancellation()
    with Workspace.create(tmp_path / "ws", blob_slide, configuration=Configuration(object_batch_size=2)) as ws:
        ws.declare_layer("cells")
        ws.declare_stage(geojson_definition(path))
        with pytest.raises(CancelledError, match="cells.geojson"):
            ws.run_stage("import", progress=lambda *args: c.cancel(), cancellation=c)
        assert ws.stage("import").status is StageStatus.CANCELLED
        assert ws.stage("import").outcome == "cancelled"
        assert ws.count(layer="cells") == 0


def test_label_mask_import_with_label_values(cells_workspace, tmp_path):
    ws = cells_workspace
    mask = numpy.zeros((600, 600), numpy.uint8)
    mask[10:25, 10:30] = 7
    mask[10:25, 30:42] = 100
    mask[150:192, 200:256] = 7
    path = write_label_mask(tmp_path / "mask.tif", mask)
    ws.declare_stage(mask_definition(path, {7: _UNKNOWN, 100: "Tumor"}, ImportPolicy.PERMISSIVE))
    result = ws.run_stage("import")
    assert (result.objects_imported, result.labels_registered) == (3, 1)   # "Tumor" is a standard label's alias
    records = sorted(ws.objects(layer="cells"), key=lambda r: (r.bbox[1], r.bbox[0]))
    assert [r.bbox for r in records] == [(10, 10, 20, 15), (30, 10, 12, 15), (200, 150, 56, 42)]
    # The stage asserts the labels on the stored objects: a label filter finds them, while
    # the record's own label stays None.
    assert [r.label for r in records] == [None, None, None]
    assert {r.bbox for r in ws.objects(layer="cells", label=_UNKNOWN)} == {(10, 10, 20, 15), (200, 150, 56, 42)}
    assert [r.bbox for r in ws.objects(layer="cells", label="tumour")] == [(30, 10, 12, 15)]
    assert [r.measurements["maskValue"] for r in records] == [7.0, 100.0, 7.0]
    assert json.loads(ws.stage("import").record)["import"]["labelValues"] == {"7": _UNKNOWN, "100": "Tumor"}


def test_label_mask_written_by_pillow_defaults_imports(cells_workspace, tmp_path):
    # Pillow's mode "L" TIFF carries no SamplesPerPixel tag; SlideIO reads it as one channel.
    ws = cells_workspace
    mask = numpy.zeros((600, 600), numpy.uint8)
    mask[10:25, 10:30] = 7
    path = tmp_path / "mask.tif"
    Image.fromarray(mask, mode="L").save(path)   # no tiffinfo
    with Image.open(path) as written:
        assert 277 not in written.tag_v2   # else this test proves nothing
    ws.declare_stage(mask_definition(path, {7: "Tumor"}))
    result = ws.run_stage("import")
    assert result.objects_imported == 1


def test_label_mask_of_another_size_is_refused_naming_the_levels(cells_workspace, tmp_path):
    ws = cells_workspace
    path = write_label_mask(tmp_path / "mask.tif", numpy.zeros((300, 300), numpy.uint8))
    ws.declare_stage(mask_definition(path))
    with pytest.raises(StageError, match="600 x 600"):   # refused before the run: names the levels' sizes
        ws.run_stage("import")
    assert ws.stage("import").status is StageStatus.PENDING


def test_dependent_stage_reads_the_imported_layer(cells_workspace, tmp_path):
    ws = cells_workspace
    path = write_geojson(tmp_path / "cells.geojson", [square(50, 50, size=100)])   # covers one disc
    ws.declare_stage(geojson_definition(path))
    ws.declare_layer("nuclei", parent="cells")
    ws.declare_stage(StageDefinition("nuclei", nuclei_spec(), writes_layers=("nuclei",), restrict_to_layer="cells"))
    assert ws.stage("nuclei").blocker is RunBlocker.DEPENDENCY_INCOMPLETE
    ws.run_stage("import")
    assert ws.run_stage("nuclei").objects_written == 1
