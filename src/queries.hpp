// Queries by names, shared by the object queries (objects.cpp) and the stage declarations
// that read a layer as a raster through a query (stages.cpp).
#pragma once

#include <pybind11/pybind11.h>

#include <slideio/processor/core/geometry.hpp>
#include <slideio/processor/core/object_query.hpp>
#include <slideio/processor/workspace/workspace.hpp>

#include <cstdint>
#include <optional>
#include <string>
#include <utility>
#include <vector>

namespace slideio_processor_python {

namespace py = pybind11;

// A query by names, as Python passes it (objects.py ObjectQuery._native): (layer, stage,
// intersecting, within rings, within predicate, label, at_least pairs, at_most pairs,
// include_in_flight, limit, attachment).
struct QueryArgs {
    std::optional<std::string> layer;
    std::optional<std::string> stage;
    std::optional<slideio::processor::Rect64> intersecting;
    std::optional<slideio::processor::Polygon> within;
    slideio::processor::SpatialPredicate predicate = slideio::processor::SpatialPredicate::Intersects;
    std::optional<std::string> label;
    std::vector<std::pair<std::string, double>> atLeast;
    std::vector<std::pair<std::string, double>> atMost;
    bool includeInFlight = false;
    std::optional<int64_t> limit;
    int32_t attachment = 0; // slideio::processor::AttachmentFilter; 0 is Any
};

// Reads the tuple. Call with the GIL held (the polygon is built from numpy arrays).
QueryArgs queryArgsOf(const py::tuple& t);

// Resolves the names and builds the library's query; an unknown layer, stage or label is an
// InvalidArgumentError naming it. Call without the GIL.
slideio::processor::ObjectQuery buildQuery(slideio::processor::Workspace& workspace, const QueryArgs& a);

} // namespace slideio_processor_python
