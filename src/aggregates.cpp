// Summaries of a _Workspace's objects by name: _summarise (the library's aggregate()) and
// _score_summary (Workspace::scoreSummary()), each returning the library's JSON text, and
// _layer_names for the layer ids a summary's object keys carry. The arguments are checked in
// Python (_aggregates.py). Every call that reaches the store runs with the GIL released, name
// resolution included.
#include "bindings.hpp"
#include "python_runtime.hpp"
#include "queries.hpp"

#include <pybind11/stl.h>

#include <slideio/processor/core/error.hpp>
#include <slideio/processor/core/ids.hpp>
#include <slideio/processor/reporting/scores.hpp>
#include <slideio/processor/storage/aggregate_query.hpp>
#include <slideio/processor/storage/layer_registry.hpp>
#include <slideio/processor/storage/store.hpp>
#include <slideio/processor/workspace/stage_registry.hpp>
#include <slideio/processor/workspace/workspace.hpp>

#include <cstdint>
#include <memory>
#include <optional>
#include <string>
#include <vector>

namespace {

namespace sp = slideio::processor;
using WorkspaceHolder = std::shared_ptr<sp::Workspace>;
using slideio_processor_python::QueryArgs;
using slideio_processor_python::buildQuery;
using slideio_processor_python::queryArgsOf;
using slideio_processor_python::readLibraryText;

[[noreturn]] void refuse(const std::string& text) {
    throw sp::InvalidArgumentError(("Workspace: " + text).c_str());
}

sp::StageId stageNamed(sp::Workspace& workspace, const std::string& name) {
    sp::StageId id;
    if (!workspace.stages().find(name.c_str(), id)) refuse("no stage named '" + name + "'");
    return id;
}

sp::LayerId layerNamed(sp::Workspace& workspace, const std::string& name) {
    sp::LayerId id;
    if (!workspace.layers().find(name.c_str(), id)) refuse("no layer named '" + name + "'");
    return id;
}

sp::LayerId semanticLayerNamed(sp::Workspace& workspace, const std::string& name) {
    const sp::LayerId id = layerNamed(workspace, name);
    if (workspace.layers().kind(id) != sp::LayerKind::Semantic) refuse("layer '" + name + "' is not a semantic layer");
    return id;
}

std::string summarise(const WorkspaceHolder& workspace, const py::tuple& query,
                      const std::optional<std::string>& measurement, const std::vector<int32_t>& statistics,
                      const std::vector<double>& percentiles, const std::vector<double>& edges, int32_t groupKind,
                      const std::optional<std::string>& groupStage, const std::optional<std::string>& groupLayer,
                      const std::optional<py::tuple>& regions, bool includeUngrouped,
                      const std::optional<std::string>& assertedBy) {
    const QueryArgs args = queryArgsOf(query);
    std::optional<QueryArgs> regionArgs;
    if (regions) regionArgs = queryArgsOf(*regions);
    py::gil_scoped_release release;
    sp::AggregateQuery aggregate;
    aggregate.selection(buildQuery(*workspace, args)).includeUngrouped(includeUngrouped);
    if (measurement) aggregate.measurement(measurement->c_str());
    for (const int32_t statistic : statistics) aggregate.statistic(static_cast<sp::Statistic>(statistic));
    for (const double p : percentiles) aggregate.percentile(p);
    if (!edges.empty()) aggregate.histogram(edges.data(), static_cast<int32_t>(edges.size()));
    switch (static_cast<sp::GroupBy>(groupKind)) {
    case sp::GroupBy::None:
        break;
    case sp::GroupBy::ProducerLabel:
        aggregate.groupByProducerLabel();
        break;
    case sp::GroupBy::LabelsOfStage:
        if (!groupStage) refuse("grouping by the labels of a stage needs the stage");
        aggregate.groupByLabelsOf(stageNamed(*workspace, *groupStage));
        break;
    case sp::GroupBy::Parent:
        aggregate.groupByParent();
        break;
    case sp::GroupBy::RegionsOf:
        if (!groupLayer) refuse("grouping by regions needs their layer");
        aggregate.groupByRegionsOf(semanticLayerNamed(*workspace, *groupLayer),
                                   regionArgs ? buildQuery(*workspace, *regionArgs) : sp::ObjectQuery());
        break;
    default:
        refuse("the grouping " + std::to_string(groupKind) + " is not one of GroupBy");
    }
    if (assertedBy) aggregate.assertedBy(stageNamed(*workspace, *assertedBy));
    const sp::AggregateResult result = workspace->aggregate(aggregate);
    return readLibraryText(
        [&result](char* buffer, int32_t capacity) { return result.toJson(buffer, capacity); });
}

std::string scoreSummary(const WorkspaceHolder& workspace, const py::tuple& query, const std::string& classes,
                         int32_t bins, int32_t positiveFrom, const std::string& classMeasurement) {
    const QueryArgs args = queryArgsOf(query);
    py::gil_scoped_release release;
    const sp::ObjectQuery cells = buildQuery(*workspace, args);
    const sp::ScoreSummary summary = workspace->scoreSummary(cells, stageNamed(*workspace, classes), bins,
                                                             positiveFrom, classMeasurement.c_str());
    return readLibraryText(
        [&summary](char* buffer, int32_t capacity) { return summary.toJson(buffer, capacity); });
}

} // namespace

void bindAggregates(py::module_& m) {
    m.def("_summarise", &summarise, py::arg("workspace"), py::arg("query"), py::arg("measurement"),
          py::arg("statistics"), py::arg("percentiles"), py::arg("edges"), py::arg("group_kind"),
          py::arg("group_stage"), py::arg("group_layer"), py::arg("regions"), py::arg("include_ungrouped"),
          py::arg("asserted_by"));
    m.def("_score_summary", &scoreSummary, py::arg("workspace"), py::arg("query"), py::arg("classes"),
          py::arg("bins"), py::arg("positive_from"), py::arg("class_measurement"));
    m.def(
        "_layer_names",
        [](const WorkspaceHolder& workspace, const std::vector<int32_t>& ids) {
            std::vector<std::string> names;
            names.reserve(ids.size());
            {
                py::gil_scoped_release release;
                for (const int32_t id : ids) names.emplace_back(workspace->layers().name(sp::LayerId(id)));
            }
            return names;
        },
        py::arg("workspace"), py::arg("ids"));
}
