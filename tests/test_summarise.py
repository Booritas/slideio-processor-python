"""Workspace.summarise (aggregate queries as a dict) and Workspace.score_summary.

nuclei_workspace holds nine discs of radius 40 centred on (100 + 200i, 100 + 200j); their
centroid.x values are 100.5, 300.5 and 500.5, and their anchors are their topmost pixels."""
import pytest

from slideio_processor import (
    ImportKind,
    InvalidArgumentError,
    ObjectQuery,
    ObjectRule,
    StageDefinition,
    Workspace,
)
from support.imports import square, write_geojson
from support.workspaces import nuclei_definition


def _classify():
    rule = ObjectRule.threshold_classes("centroid.x", [200, 300, 400], ["n", "w", "m", "s"])
    return StageDefinition("classify", selects_objects=ObjectQuery(layer="nuclei"), object_rule=rule)


def _import_regions(ws, tmp_path):
    path = write_geojson(tmp_path / "regions.geojson",
                         [square(0, 0, 200), square(200, 0, 200), square(0, 200, 400)])
    ws.declare_layer("regions")
    ws.declare_stage(StageDefinition("regions", None, writes_layers=("regions",),
                                     imports_file=(ImportKind.GEOJSON, path)))
    ws.run_stage("regions")


@pytest.fixture
def classified_workspace(nuclei_workspace):
    nuclei_workspace.declare_stage(_classify())
    nuclei_workspace.run_stage("classify")
    return nuclei_workspace


@pytest.fixture
def regions_workspace(blob_slide, tmp_path):
    with Workspace.create(tmp_path / "regions_ws", blob_slide, pixel_size_um=1.0) as ws:
        ws.declare_layer("nuclei")
        ws.declare_stage(nuclei_definition())
        ws.run_stage("nuclei")
        _import_regions(ws, tmp_path)
        yield ws


@pytest.fixture
def scored_workspace(regions_workspace):
    ws = regions_workspace
    ws.declare_stage(_classify())
    ws.declare_stage(StageDefinition("score", selects_objects=ObjectQuery(layer="regions"), reads_layers=("nuclei",),
                                     depends_on=("classify",),
                                     object_rule=ObjectRule.score("nuclei", "classify", 4, "k")))
    ws.run_stage("classify")
    ws.run_stage("score")
    return ws


def test_count_and_moments_match_summary(nuclei_workspace):
    ws = nuclei_workspace
    s = ws.summarise(layer="nuclei", measurement="area", statistics=("count", "sum", "mean", "std_dev", "min", "max"))
    assert s["groupBy"] == "None" and "assertedBy" not in s
    assert s["statistics"] == ["Count", "Sum", "Mean", "StdDev", "Min", "Max"]
    g = s["groups"][0]
    r = ws.summary(layer="nuclei", measurements=["area"]).measurements["area"]
    assert g["key"] is None and g["count"] == 9 and g["measured"] == 9
    assert g["mean"] == pytest.approx(r.mean) and g["min"] == r.min and g["max"] == r.max
    assert g["sum"] == pytest.approx(9 * r.mean) and g["stdDev"] == pytest.approx(r.std)


def test_an_object_query_is_the_selection(nuclei_workspace):
    s = nuclei_workspace.summarise(ObjectQuery(layer="nuclei", at_least={"centroid.x": 200.0}))
    assert [g["count"] for g in s["groups"]] == [6]


def test_percentiles_and_histogram(nuclei_workspace):
    g = nuclei_workspace.summarise(layer="nuclei", measurement="centroid.x", percentiles=(50,),
                                   bins=(0, 200, 400, 600))["groups"][0]
    assert g["percentiles"] == [{"p": 50.0, "value": 300.5}]
    assert g["histogram"] == {"edges": [0.0, 200.0, 400.0, 600.0], "counts": [3, 3, 3], "below": 0, "above": 0}


def test_histogram_below_and_above(nuclei_workspace):
    g = nuclei_workspace.summarise(layer="nuclei", measurement="centroid.x", bins=(150, 450))["groups"][0]
    assert g["histogram"] == {"edges": [150.0, 450.0], "counts": [3], "below": 3, "above": 3}


def test_group_by_labels_of_a_stage(classified_workspace):
    ws = classified_workspace
    s = ws.summarise(layer="nuclei", group_by=("labels_of", "classify"))
    assert s["groupBy"] == "LabelsOfStage"
    expected = {"n": 3, "m": 3, "s": 3}  # x 100 -> n, 300 -> m, 500 -> s
    assert {g["key"]["label"]: g["count"] for g in s["groups"] if g["key"] is not None} == expected
    # Every disc has a label; test_include_ungrouped_false_drops_the_unlabelled covers the others.


def test_include_ungrouped_false_drops_the_unlabelled(nuclei_workspace):
    ws = nuclei_workspace
    rule = ObjectRule.threshold_classes("centroid.x", [200, 300, 400], ["n", "w", "m", "s"])
    ws.declare_stage(StageDefinition(
        "classify", selects_objects=ObjectQuery(layer="nuclei", intersecting=(0, 0, 250, 600)), object_rule=rule))
    ws.run_stage("classify")  # labels the three discs at x 100 only

    def groups(**more):
        s = ws.summarise(layer="nuclei", group_by=("labels_of", "classify"), **more)
        return [(g["key"] and g["key"]["label"], g["count"]) for g in s["groups"]]

    assert sorted(groups(), key=str) == [("n", 3), (None, 6)]
    assert groups(include_ungrouped=False) == [("n", 3)]


@pytest.mark.parametrize("group_by, named", [("label", "ProducerLabel"), ("parent", "Parent")])
def test_group_by_producer_label_and_parent(regions_workspace, group_by, named):
    s = regions_workspace.summarise(layer="nuclei", group_by=group_by)
    # connected components gives no label and the nuclei have no parent: one ungrouped group
    assert s["groupBy"] == named
    assert [(g["key"], g["count"]) for g in s["groups"]] == [(None, 9)]


def test_group_by_regions_with_density(regions_workspace):
    s = regions_workspace.summarise(layer="nuclei", group_by=("regions_of", "regions"),
                                    statistics=("count", "density"))
    assert s["groupBy"] == "RegionsOf" and s["areaUnit"] == "um2" and s["densityUnit"] == "per_mm2"
    regions = [g for g in s["groups"] if g["key"] is not None]
    ungrouped = [g for g in s["groups"] if g["key"] is None]
    assert [g["key"]["object"]["layer"] for g in regions] == ["regions"] * 3  # the layer name, not the id
    # (0,0)-(200,200) holds 1 disc; (200,0)-(400,200) 1; (0,200)-(400,600) 4.
    assert sorted(g["count"] for g in regions) == [1, 1, 4]
    # 1 per 0.04 mm2 and 4 per 0.16 mm2.
    assert all(g["densityPerSquareMillimetre"] == pytest.approx(25.0) for g in regions)
    assert [g["count"] for g in ungrouped] == [3]  # the three discs at x 500


def test_area_fraction_under_regions(regions_workspace):
    s = regions_workspace.summarise(layer="nuclei", group_by=("regions_of", "regions"), measurement="area",
                                    statistics=("sum", "area_fraction"))
    regions = sorted((g for g in s["groups"] if g["key"] is not None), key=lambda g: g["sum"])
    assert [g["count"] for g in regions] == [1, 1, 4]
    assert [g["areaSquareMicrometres"] for g in regions] == pytest.approx([40000.0, 40000.0, 160000.0])
    disc = regions_workspace.summarise(layer="nuclei", measurement="area",
                                       statistics=("sum",))["groups"][0]["sum"] / 9  # nine equal discs
    assert [g["sum"] for g in regions] == pytest.approx([disc, disc, 4 * disc])
    for g in regions:
        assert g["areaFraction"] == pytest.approx(g["sum"] / g["areaSquareMicrometres"])


def test_include_ungrouped_false_and_narrowed_regions(regions_workspace):
    s = regions_workspace.summarise(layer="nuclei", group_by=("regions_of", "regions"), include_ungrouped=False,
                                    regions=ObjectQuery(intersecting=(50, 250, 10, 10)))
    assert [(g["key"]["object"]["layer"], g["count"]) for g in s["groups"]] == [("regions", 4)]


def test_asserted_by_reads_the_named_stage(classified_workspace):
    s = classified_workspace.summarise(layer="nuclei", measurement="class", asserted_by="classify",
                                       statistics=("count", "sum"))
    assert s["assertedBy"] == "classify"
    assert s["groups"][0]["measured"] == 9 and s["groups"][0]["sum"] == 15.0  # 0*3 + 2*3 + 3*3


def test_region_scores_read_through_summarise(scored_workspace):
    ws = scored_workspace

    def figure(rect, name):  # one region's asserted figure
        g = ws.summarise(layer="regions", intersecting=rect, measurement=name, asserted_by="score",
                         statistics=("sum",))["groups"][0]
        assert g["count"] == 1 and g["measured"] == 1
        return g["sum"]

    # (0,0)-(200,200): one disc at x 100, bin 0.
    # (200,0)-(400,200): one disc at x 300, bin 2; allred 5 + 2.
    # (0,200)-(400,600): four discs, bins {2, 0, 2, 0}; allred 4 + 2.
    for rect, cells, positive, positivity, h, allred in [
            ((50, 50, 10, 10), 1, 0, 0.0, 0.0, 0.0),
            ((250, 50, 10, 10), 1, 1, 1.0, 200.0, 7.0),
            ((50, 250, 10, 10), 4, 2, 0.5, 100.0, 6.0)]:
        figures = [figure(rect, f"k.{n}") for n in ("cells", "positive", "positivity", "h_score", "allred")]
        assert figures == [cells, positive, positivity, h, allred]


@pytest.mark.parametrize("arguments", [
    dict(group_by=("labels_of", "nothere")),
    dict(group_by=("regions_of", "nothere")),
    dict(measurement="area", asserted_by="nothere"),
])
def test_summarise_names_an_unknown_stage_or_layer(nuclei_workspace, arguments):
    with pytest.raises(InvalidArgumentError, match="^Workspace: .*'nothere'"):
        nuclei_workspace.summarise(layer="nuclei", **arguments)


@pytest.mark.parametrize("arguments, error, named", [
    (dict(statistics=("median",)), InvalidArgumentError, "'median'"),
    (dict(statistics="count"), TypeError, "'count'"),
    (dict(statistics=(1,)), TypeError, "1"),
    (dict(measurement=3), TypeError, "3"),
    (dict(measurement=""), InvalidArgumentError, "''"),
    (dict(percentiles=50), TypeError, "50"),
    (dict(percentiles=("5",)), TypeError, "'5'"),
    (dict(percentiles=(float("nan"),)), InvalidArgumentError, "nan"),
    (dict(bins=(1,)), InvalidArgumentError, "(1,)"),
    (dict(bins=()), InvalidArgumentError, "()"),
    (dict(bins=(2, 1)), InvalidArgumentError, "(2, 1)"),
    (dict(bins=(0, float("inf"))), InvalidArgumentError, "inf"),
    (dict(bins=(0, 10**400)), InvalidArgumentError, "1000"),
    (dict(group_by="parent "), InvalidArgumentError, "'parent '"),
    (dict(group_by=("labels_of",)), InvalidArgumentError, "('labels_of',)"),
    (dict(group_by=("parent", "x")), InvalidArgumentError, "('parent', 'x')"),
    (dict(group_by=("labels_of", 3)), TypeError, "3"),
    (dict(group_by=5), TypeError, "5"),
    (dict(regions=ObjectQuery(), group_by="label"), InvalidArgumentError, "regions"),
    (dict(regions=ObjectQuery()), InvalidArgumentError, "regions"),
    (dict(regions="regions", group_by=("regions_of", "nuclei")), TypeError, "'regions'"),
    (dict(include_ungrouped=1), TypeError, "1"),
    (dict(asserted_by=3, measurement="area"), TypeError, "3"),
])
def test_summarise_refuses_bad_arguments(nuclei_workspace, arguments, error, named):
    with pytest.raises(error, match="^Workspace: ") as info:
        nuclei_workspace.summarise(layer="nuclei", **arguments)
    assert named in str(info.value)


@pytest.mark.parametrize("arguments, named", [
    (dict(statistics=("mean",)), "needs a measurement"),
    (dict(percentiles=(101,), measurement="area"), "percentile"),
    (dict(limit=1), "limit"),
])
def test_summarise_passes_the_library_refusals_through(nuclei_workspace, arguments, named):
    with pytest.raises(InvalidArgumentError, match=f"^AggregateQuery: .*{named}"):
        nuclei_workspace.summarise(layer="nuclei", **arguments)


def test_score_summary_figures(classified_workspace):
    s = classified_workspace.score_summary(layer="nuclei", classes="classify", bins=4)
    assert (s["cells"], s["unclassified"], s["counts"], s["positive"]) == (9, 0, [3, 0, 3, 3], 6)
    # h_score: (1*0 + 2*3 + 3*3) * 100 / 9; allred: 6 of 9 is exactly two thirds -> proportion 4;
    # mean bin 15 / 6 = 2.5 -> floor(3.0) = 3 -> 7.
    assert s["positivity"] == pytest.approx(6 / 9) and s["hScore"] == pytest.approx(1500 / 9) and s["allred"] == 7.0
    assert s["bins"] == 4 and s["positiveFrom"] == 1 and s["minimumCells"] == 1
    assert (s["classifier"], s["classMeasurement"]) == ("classify", "class")


def test_score_summary_before_the_classifier_ran(nuclei_workspace):
    nuclei_workspace.declare_stage(_classify())
    s = nuclei_workspace.score_summary(layer="nuclei", classes="classify", bins=4)
    assert (s["cells"], s["unclassified"]) == (0, 9)
    assert s["classifier"] == "classify"
    assert "positivity" not in s and "hScore" not in s and "allred" not in s


@pytest.mark.parametrize("arguments, error, named", [
    (dict(bins=3), InvalidArgumentError, "bins must be 2 or 4"),
    (dict(positive_from=4), InvalidArgumentError, "positiveFrom"),
    (dict(classes="nothere"), InvalidArgumentError, "'nothere'"),
    (dict(class_measurement=""), InvalidArgumentError, "class_measurement"),
    (dict(classes=""), InvalidArgumentError, "classes"),
    (dict(classes=None), TypeError, "None"),
    (dict(bins=4.0), TypeError, "4.0"),
    (dict(bins=2**40), InvalidArgumentError, str(2**40)),
    (dict(positive_from=True), TypeError, "True"),
    (dict(bins=2), InvalidArgumentError, 'bins is 2 but stage "classify" produces 4 bins'),
    (dict(class_measurement="grade"), InvalidArgumentError,
     'classMeasurement is "grade" but stage "classify" asserts "class"'),
])
def test_score_summary_refusals(classified_workspace, arguments, error, named):
    call = {"classes": "classify", "bins": 4, **arguments}
    with pytest.raises(error) as info:
        classified_workspace.score_summary(layer="nuclei", **call)
    assert named in str(info.value)


def test_a_closed_workspace_refuses(classified_workspace):
    from slideio_processor import IoError

    classified_workspace.close()
    with pytest.raises(IoError):
        classified_workspace.summarise(layer="nuclei")
    with pytest.raises(IoError):
        classified_workspace.score_summary(layer="nuclei", classes="classify", bins=4)


def test_regions_of_primitive_layer_names_it(nuclei_workspace):
    nuclei_workspace.declare_primitive_layer("prim")
    with pytest.raises(InvalidArgumentError, match="^Workspace: layer 'prim' is not a semantic layer$"):
        nuclei_workspace.summarise(layer="nuclei", group_by=("regions_of", "prim"))


def test_regions_in_flight_refused(regions_workspace):
    with pytest.raises(InvalidArgumentError, match="^Workspace: regions cannot set include_in_flight"):
        regions_workspace.summarise(layer="nuclei", group_by=("regions_of", "regions"),
                                    regions=ObjectQuery(include_in_flight=True))
