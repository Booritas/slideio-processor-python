// Stages: _PipelineSpec (the library's spec, through its JSON form) and the stage registry
// of a _Workspace by name. Every call that reaches the workspace runs with the GIL released;
// the Python arguments are converted before and the answers built after.
#include "bindings.hpp"
#include "progress.hpp"
#include "queries.hpp"

#include <pybind11/stl.h>

#include <slideio/processor/core/control.hpp>
#include <slideio/processor/core/error.hpp>
#include <slideio/processor/core/flow.hpp>
#include <slideio/processor/core/ids.hpp>
#include <slideio/processor/pipeline/operation_parameters.hpp>
#include <slideio/processor/pipeline/pipeline_spec.hpp>
#include <slideio/processor/storage/layer_registry.hpp>
#include <slideio/processor/storage/raster_store.hpp>
#include <slideio/processor/storage/stage_state_reader.hpp>
#include <slideio/processor/storage/store.hpp>
#include <slideio/processor/storage/types.hpp>
#include <slideio/processor/workspace/stage_definition.hpp>
#include <slideio/processor/workspace/stage_registry.hpp>
#include <slideio/processor/workspace/stage_runner.hpp>
#include <slideio/processor/workspace/workspace.hpp>

#include <cstdint>
#include <exception>
#include <memory>
#include <optional>
#include <string>
#include <tuple>
#include <utility>
#include <vector>

namespace {

namespace sp = slideio::processor;

[[noreturn]] void refuse(const std::string& text) {
    throw sp::InvalidArgumentError(("Workspace: " + text).c_str());
}

std::string specJson(const sp::PipelineSpec& spec) {
    const int32_t length = spec.toJson(nullptr, 0);
    std::string text(static_cast<size_t>(length) + 1, '\0');
    spec.toJson(text.data(), length + 1);
    text.resize(static_cast<size_t>(length));
    return text;
}

sp::LayerId layerOf(sp::Workspace& workspace, const std::string& name) {
    sp::LayerId id;
    if (!workspace.layers().find(name.c_str(), id)) refuse("no layer named '" + name + "'");
    return id;
}

sp::RasterId rasterOf(sp::Workspace& workspace, const std::string& name) {
    sp::RasterId id;
    if (!workspace.store()->rasters().find(name.c_str(), id)) refuse("no raster named '" + name + "'");
    return id;
}

sp::StageId stageOf(sp::StageRegistry& stages, const std::string& name) {
    sp::StageId id;
    if (!stages.find(name.c_str(), id)) refuse("no stage named '" + name + "'");
    return id;
}

// A stage definition by names, as Python passes it.
struct DefinitionNames {
    std::string name;
    std::vector<std::string> readsLayers;
    std::vector<std::string> writesLayers;
    std::vector<std::string> annotatesLayers;
    std::vector<std::string> dependsOn;
    std::optional<std::string> writesRaster;
    std::vector<std::pair<std::string, std::string>> readsRasters;
    // (binding, layer, content, query): the query, when set, selects the objects the
    // binding holds; its layer is the entry's layer.
    std::vector<std::tuple<std::string, std::string, int32_t, std::optional<slideio_processor_python::QueryArgs>>>
        readsLayersAsRaster;
    std::optional<std::string> restrictToLayer;
    // Set for an import stage, which has no pipeline; the policy and the label values count
    // only then.
    std::optional<int32_t> importKind;
    std::optional<std::string> importPath;
    int32_t importPolicy = 0;
    std::vector<std::pair<int64_t, std::string>> labelValues;
    // Set together for an object stage, which has neither a pipeline nor an import.
    std::optional<slideio_processor_python::QueryArgs> selectsObjects;
    std::optional<std::pair<std::string, sp::OperationParameters>> objectRule;
};

sp::LayerRasterContent contentOf(int32_t value) {
    if (value < static_cast<int32_t>(sp::LayerRasterContent::Label) ||
        value > static_cast<int32_t>(sp::LayerRasterContent::ObjectAnchor)) {
        refuse("the layer raster content " + std::to_string(value) + " is not a LayerRasterContent");
    }
    return static_cast<sp::LayerRasterContent>(value);
}

sp::ImportKind importKindOf(int32_t value) {
    if (value < static_cast<int32_t>(sp::ImportKind::GeoJson) ||
        value > static_cast<int32_t>(sp::ImportKind::LabelMask)) {
        refuse("the import kind " + std::to_string(value) + " is not an ImportKind");
    }
    return static_cast<sp::ImportKind>(value);
}

sp::ImportPolicy importPolicyOf(int32_t value) {
    if (value < static_cast<int32_t>(sp::ImportPolicy::Strict) ||
        value > static_cast<int32_t>(sp::ImportPolicy::Permissive)) {
        refuse("the import policy " + std::to_string(value) + " is not an ImportPolicy");
    }
    return static_cast<sp::ImportPolicy>(value);
}

// An object rule's parameters, of the kinds stages.py's ObjectRule lets through: bool, int,
// float, str, a list of floats (or ints) or a list of strings. Call with the GIL held.
sp::OperationParameters ruleParametersOf(const py::list& entries) {
    sp::OperationParameters parameters;
    for (const py::handle item : entries) {
        const auto entry = item.cast<py::tuple>();
        const auto key = entry[0].cast<std::string>();
        const py::object value = entry[1];
        // bool before int: a Python bool is an int.
        if (py::isinstance<py::bool_>(value)) {
            parameters.setBool(key.c_str(), value.cast<bool>());
        } else if (py::isinstance<py::int_>(value)) {
            parameters.setInt(key.c_str(), value.cast<int64_t>());
        } else if (py::isinstance<py::float_>(value)) {
            parameters.setDouble(key.c_str(), value.cast<double>());
        } else if (py::isinstance<py::str>(value)) {
            parameters.setString(key.c_str(), value.cast<std::string>().c_str());
        } else if (py::isinstance<py::list>(value)) {
            const auto items = value.cast<py::list>();
            if (!items.empty() && py::isinstance<py::str>(items[0])) {
                const auto strings = value.cast<std::vector<std::string>>();
                std::vector<const char*> pointers;
                pointers.reserve(strings.size());
                for (const std::string& text : strings) pointers.push_back(text.c_str());
                parameters.setStringArray(key.c_str(), pointers.data(), static_cast<int32_t>(pointers.size()));
            } else {
                const auto numbers = value.cast<std::vector<double>>();
                parameters.setDoubleArray(key.c_str(), numbers.data(), static_cast<int32_t>(numbers.size()));
            }
        } else {
            throw sp::InternalError(("Workspace: the rule parameter '" + key + "' is of no known kind").c_str());
        }
    }
    return parameters;
}

// Resolves every name and declares the stage; returns its name. spec is null for an import
// or an object stage. Call with the GIL released.
std::string declareStage(sp::Workspace& workspace, const DefinitionNames& names, const sp::PipelineSpec* spec) {
    sp::StageDefinition definition(names.name.c_str());
    if (spec != nullptr) definition.pipeline(*spec);
    if (names.importKind) {
        // The library refuses an empty path when the stage is declared.
        definition.importsFile(importKindOf(*names.importKind), names.importPath.value_or("").c_str());
        definition.importPolicy(importPolicyOf(names.importPolicy));
        for (const auto& [value, label] : names.labelValues) definition.labelValue(value, label.c_str());
    }
    if (names.objectRule) {
        definition.selectsObjects(slideio_processor_python::buildQuery(workspace, *names.selectsObjects));
        definition.objectRule(names.objectRule->first.c_str(), names.objectRule->second);
    }
    for (const std::string& layer : names.readsLayers) definition.readsLayer(layerOf(workspace, layer));
    for (const std::string& layer : names.writesLayers) definition.writesLayer(layerOf(workspace, layer));
    for (const std::string& layer : names.annotatesLayers) definition.annotatesLayer(layerOf(workspace, layer));
    for (const std::string& stage : names.dependsOn) definition.dependsOn(stage.c_str());
    if (names.writesRaster) definition.writesRaster(rasterOf(workspace, *names.writesRaster));
    for (const auto& [binding, raster] : names.readsRasters) {
        definition.readsRaster(binding.c_str(), rasterOf(workspace, raster));
    }
    for (const auto& [binding, layer, content, query] : names.readsLayersAsRaster) {
        if (query) {
            definition.readsLayerAsRaster(binding.c_str(), slideio_processor_python::buildQuery(workspace, *query),
                                          contentOf(content));
        } else {
            definition.readsLayerAsRaster(binding.c_str(), layerOf(workspace, layer), contentOf(content));
        }
    }
    if (names.restrictToLayer) definition.restrictToLayer(layerOf(workspace, *names.restrictToLayer));
    sp::StageRegistry& stages = workspace.stages();
    return stages.name(stages.declare(definition));
}

struct StageRow {
    std::string name;
    int32_t status;
    bool stale;
    bool deterministic;
    int64_t completedAtUnixMs;
    std::vector<std::string> dependencies;
    std::vector<std::string> unresolved;
    bool runnable;
    int32_t blocker;
    std::optional<std::string> blockerName;
    std::string record;
    std::string outcome;
    std::string counters;
};

// Reads what the registry reports about a stage. Call with the GIL released.
StageRow stageRow(sp::Workspace& workspace, const std::string& name) {
    sp::StageRegistry& stages = workspace.stages();
    const sp::StageId id = stageOf(stages, name);
    StageRow row;
    row.name = stages.name(id);
    row.status = static_cast<int32_t>(stages.status(id));
    row.stale = stages.isStale(id);
    row.deterministic = stages.isDeterministic(id);
    row.completedAtUnixMs = stages.completedAtUnixMs(id);
    const int32_t dependencyCount = stages.dependencyCount(id);
    for (int32_t i = 0; i < dependencyCount; ++i) {
        row.dependencies.emplace_back(stages.name(stages.dependencyAt(id, i)));
    }
    const int32_t unresolvedCount = stages.unresolvedDependencyCount(id);
    for (int32_t i = 0; i < unresolvedCount; ++i) row.unresolved.emplace_back(stages.unresolvedDependencyAt(id, i));
    // runBlocker reads in one hold of the registry mutex; runnable is derived from it, as
    // isRunnable() is exactly "runBlocker() == None", so the two never disagree.
    const char* blockerName = nullptr;
    const sp::RunBlocker blocker = stages.runBlocker(id, blockerName);
    row.blocker = static_cast<int32_t>(blocker);
    row.runnable = blocker == sp::RunBlocker::None;
    if (blockerName != nullptr) row.blockerName = std::string(blockerName);
    row.record = stages.configuration(id);
    const sp::StageStateReader& states = workspace.store()->stageStates();
    row.outcome = states.outcome(id);
    row.counters = states.counters(id);
    return row;
}

std::vector<std::string> stageNames(sp::Workspace& workspace) {
    sp::StageRegistry& stages = workspace.stages();
    std::vector<std::string> names;
    const int32_t count = stages.count();
    for (int32_t i = 0; i < count; ++i) names.emplace_back(stages.name(stages.at(i)));
    return names;
}

void markStale(sp::Workspace& workspace, const std::string& name, bool downstream) {
    sp::StageRegistry& stages = workspace.stages();
    // The library refuses a read-only workspace before resolving the stage; do the same.
    if (workspace.isReadOnly()) {
        throw sp::IoError("Workspace: the workspace is read-only");
    }
    const sp::StageId id = stageOf(stages, name);
    if (downstream) {
        stages.markAffectedStale(id);
    } else {
        stages.markStale(id);
    }
}

struct StageRunRow {
    std::string name;
    bool rerun = false;
    int64_t objectsWritten = 0;
    int64_t edgesAsserted = 0;
    int64_t truncatedObjects = 0;
    int64_t droppedPixels = 0;
    int64_t removedObjects = 0;
    int64_t keptWholeObjects = 0;
    int64_t oversizeObjects = 0;
    int64_t mergedObjects = 0;
    int64_t objectsImported = 0;
    int64_t labelsRegistered = 0;
    int64_t featuresSkipped = 0;
    int64_t objectsAnnotated = 0;
    int64_t objectsSkipped = 0;
};

// Runs a stage with the GIL released for the whole library run (the name lookup and the
// runner's construction included: both read the workspace). Returns (name, rerun,
// objects_written, edges_asserted, truncated_objects, dropped_pixels, removed_objects,
// kept_whole_objects, oversize_objects, merged_objects, objects_imported, labels_registered,
// features_skipped, objects_annotated, objects_skipped).
py::tuple runStage(sp::Workspace& workspace, const std::string& name, const py::object& progress,
                   sp::CancellationSource& source) {
    std::unique_ptr<PythonProgress> observer;
    if (!progress.is_none()) observer = std::make_unique<PythonProgress>(progress, source);

    StageRunRow row;
    std::exception_ptr failure;
    {
        py::gil_scoped_release release;
        try {
            sp::StageRegistry& stages = workspace.stages();
            const sp::StageId id = stageOf(stages, name);
            row.name = stages.name(id);
            sp::StageRunner runner(workspace, id);
            runner.progress(observer.get()).cancellation(source.token());
            runner.run();
            row.rerun = runner.isRerun();
            row.objectsWritten = runner.objectsWritten();
            row.edgesAsserted = runner.edgesAsserted();
            row.truncatedObjects = runner.truncatedObjects();
            row.droppedPixels = runner.droppedPixels();
            row.removedObjects = runner.removedObjects();
            row.keptWholeObjects = runner.keptWholeObjects();
            row.oversizeObjects = runner.oversizeObjects();
            row.mergedObjects = runner.mergedObjects();
            row.objectsImported = runner.objectsImported();
            row.labelsRegistered = runner.labelsRegistered();
            row.featuresSkipped = runner.featuresSkipped();
            row.objectsAnnotated = runner.objectsAnnotated();
            row.objectsSkipped = runner.objectsSkipped();
        } catch (...) {
            failure = std::current_exception();
        }
    }

    if (observer) {
        const py::object kept = observer->kept();
        if (kept) raiseKept(kept, failure);
    }
    if (failure) std::rethrow_exception(failure);
    return py::make_tuple(row.name, row.rerun, row.objectsWritten, row.edgesAsserted, row.truncatedObjects,
                          row.droppedPixels, row.removedObjects, row.keptWholeObjects, row.oversizeObjects,
                          row.mergedObjects, row.objectsImported, row.labelsRegistered, row.featuresSkipped,
                          row.objectsAnnotated, row.objectsSkipped);
}

} // namespace

void bindStages(py::module_& m) {
    using Release = py::call_guard<py::gil_scoped_release>;

    // A spec holds no workspace and takes no lock: its calls keep the GIL.
    py::class_<sp::PipelineSpec>(m, "_PipelineSpec")
        .def_static("from_json", [](const std::string& text) { return sp::PipelineSpec::fromJson(text.c_str()); },
                    py::arg("text"))
        .def("to_json", &specJson)
        .def("equals", &sp::PipelineSpec::equals, py::arg("other"));

    m.def(
        "_declare_stage",
        [](sp::Workspace& workspace, const std::string& name, const std::optional<sp::PipelineSpec>& spec,
           std::vector<std::string> readsLayers, std::vector<std::string> writesLayers,
           std::vector<std::string> annotatesLayers, std::vector<std::string> dependsOn,
           std::optional<std::string> writesRaster, std::vector<std::pair<std::string, std::string>> readsRasters,
           const py::list& readsLayersAsRaster, std::optional<std::string> restrictToLayer,
           std::optional<int32_t> importKind, std::optional<std::string> importPath, int32_t importPolicy,
           std::vector<std::pair<int64_t, std::string>> labelValues, const py::object& selectsObjects,
           const py::object& objectRule) {
            // The entries are read with the GIL held (a query's polygon comes from numpy
            // arrays); the library calls run without it.
            std::vector<std::tuple<std::string, std::string, int32_t, std::optional<slideio_processor_python::QueryArgs>>>
                layerRasters;
            for (const py::handle item : readsLayersAsRaster) {
                const auto entry = item.cast<py::tuple>();
                std::optional<slideio_processor_python::QueryArgs> query;
                if (!entry[3].is_none()) query = slideio_processor_python::queryArgsOf(entry[3].cast<py::tuple>());
                layerRasters.emplace_back(entry[0].cast<std::string>(), entry[1].cast<std::string>(),
                                          entry[2].cast<int32_t>(), std::move(query));
            }
            std::optional<slideio_processor_python::QueryArgs> selection;
            std::optional<std::pair<std::string, sp::OperationParameters>> rule;
            if (!objectRule.is_none()) {
                selection = slideio_processor_python::queryArgsOf(selectsObjects.cast<py::tuple>());
                const auto pair = objectRule.cast<py::tuple>();
                rule.emplace(pair[0].cast<std::string>(), ruleParametersOf(pair[1].cast<py::list>()));
            }
            py::gil_scoped_release release;
            const DefinitionNames names{name,
                                        std::move(readsLayers),
                                        std::move(writesLayers),
                                        std::move(annotatesLayers),
                                        std::move(dependsOn),
                                        std::move(writesRaster),
                                        std::move(readsRasters),
                                        std::move(layerRasters),
                                        std::move(restrictToLayer),
                                        importKind,
                                        std::move(importPath),
                                        importPolicy,
                                        std::move(labelValues),
                                        std::move(selection),
                                        std::move(rule)};
            return declareStage(workspace, names, spec ? &*spec : nullptr);
        },
        py::arg("workspace"), py::arg("name"), py::arg("spec"), py::arg("reads_layers"), py::arg("writes_layers"),
        py::arg("annotates_layers"), py::arg("depends_on"), py::arg("writes_raster"), py::arg("reads_rasters"),
        py::arg("reads_layers_as_raster"), py::arg("restrict_to_layer"), py::arg("import_kind"),
        py::arg("import_path"), py::arg("import_policy"), py::arg("label_values"), py::arg("selects_objects"),
        py::arg("object_rule"));

    m.def("_stage_names", &stageNames, py::arg("workspace"), Release());

    m.def(
        "_stage_info",
        [](sp::Workspace& workspace, const std::string& name) {
            StageRow row;
            {
                py::gil_scoped_release release;
                row = stageRow(workspace, name);
            }
            return py::make_tuple(row.name, row.status, row.stale, row.deterministic, row.completedAtUnixMs,
                                  py::tuple(py::cast(row.dependencies)), py::tuple(py::cast(row.unresolved)),
                                  row.runnable, row.blocker,
                                  row.blockerName ? py::object(py::str(*row.blockerName)) : py::object(py::none()),
                                  row.record, row.outcome, row.counters);
        },
        py::arg("workspace"), py::arg("name"));

    m.def("_mark_stale", &markStale, py::arg("workspace"), py::arg("name"), py::arg("downstream"), Release());

    // Releases the GIL itself, around the library run only.
    m.def("_run_stage", &runStage, py::arg("workspace"), py::arg("name"), py::arg("progress"),
          py::arg("cancellation"));
}
