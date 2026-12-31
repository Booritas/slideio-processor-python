// Queries by names: see queries.hpp.
#include "queries.hpp"

#include <pybind11/numpy.h>
#include <pybind11/stl.h>

#include <slideio/processor/core/error.hpp>
#include <slideio/processor/core/ids.hpp>
#include <slideio/processor/storage/layer_registry.hpp>
#include <slideio/processor/storage/store.hpp>
#include <slideio/processor/storage/vocabulary_registry.hpp>
#include <slideio/processor/workspace/stage_registry.hpp>

namespace slideio_processor_python {

namespace sp = slideio::processor;

namespace {

[[noreturn]] void refuse(const std::string& text) {
    throw sp::InvalidArgumentError(("Workspace: " + text).c_str());
}

} // namespace

QueryArgs queryArgsOf(const py::tuple& t) {
    if (t.size() != 11) refuse("a query must be an 11-tuple");
    QueryArgs a;
    a.layer = t[0].cast<std::optional<std::string>>();
    a.stage = t[1].cast<std::optional<std::string>>();
    if (!t[2].is_none()) {
        const auto r = t[2].cast<std::tuple<int64_t, int64_t, int64_t, int64_t>>();
        a.intersecting = sp::Rect64{std::get<0>(r), std::get<1>(r), std::get<2>(r), std::get<3>(r)};
    }
    if (!t[3].is_none()) {
        sp::Polygon polygon;
        for (const py::handle ring : t[3].cast<py::list>()) {
            const auto pair = ring.cast<py::tuple>();
            const auto points = pair[0].cast<py::array_t<int64_t, py::array::c_style | py::array::forcecast>>();
            if (points.ndim() != 2 || points.shape(1) != 2) refuse("a ring's points must have shape (n, 2)");
            std::vector<sp::Point64> vertices(static_cast<size_t>(points.shape(0)));
            for (size_t i = 0; i < vertices.size(); ++i) {
                vertices[i] = sp::Point64{points.at(static_cast<py::ssize_t>(i), 0),
                                          points.at(static_cast<py::ssize_t>(i), 1)};
            }
            polygon.addRing(vertices.data(), static_cast<int64_t>(vertices.size()), pair[1].cast<bool>());
        }
        a.within = std::move(polygon);
    }
    const auto predicate = t[4].cast<int32_t>();
    if (predicate != static_cast<int32_t>(sp::SpatialPredicate::Intersects) &&
        predicate != static_cast<int32_t>(sp::SpatialPredicate::ContainedBy) &&
        predicate != static_cast<int32_t>(sp::SpatialPredicate::AnchorInside)) {
        refuse("the spatial predicate " + std::to_string(predicate) + " is not one of SpatialPredicate");
    }
    a.predicate = static_cast<sp::SpatialPredicate>(predicate);
    a.label = t[5].cast<std::optional<std::string>>();
    a.atLeast = t[6].cast<std::vector<std::pair<std::string, double>>>();
    a.atMost = t[7].cast<std::vector<std::pair<std::string, double>>>();
    a.includeInFlight = t[8].cast<bool>();
    a.limit = t[9].cast<std::optional<int64_t>>();
    a.attachment = t[10].cast<int32_t>();
    return a;
}

sp::ObjectQuery buildQuery(sp::Workspace& workspace, const QueryArgs& a) {
    sp::ObjectQuery q;
    if (a.layer) {
        sp::LayerId id;
        if (!workspace.layers().find(a.layer->c_str(), id)) refuse("no layer named '" + *a.layer + "'");
        q.layer(id);
    }
    if (a.stage) {
        sp::StageId id;
        if (!workspace.stages().find(a.stage->c_str(), id)) refuse("no stage named '" + *a.stage + "'");
        q.stage(id);
    }
    if (a.intersecting) q.intersecting(*a.intersecting);
    if (a.within) q.withinPolygon(*a.within, a.predicate);
    if (a.label) {
        sp::LabelId id;
        if (!workspace.store()->vocabulary().find(a.label->c_str(), id)) refuse("no label named '" + *a.label + "'");
        q.label(id);
    }
    for (const auto& [name, value] : a.atLeast) q.measurementAtLeast(name.c_str(), value);
    for (const auto& [name, value] : a.atMost) q.measurementAtMost(name.c_str(), value);
    if (a.includeInFlight) q.visibility(sp::StageVisibility::IncludeInFlight);
    if (a.limit) q.limit(*a.limit);
    if (a.attachment != 0) q.attachment(static_cast<sp::AttachmentFilter>(a.attachment));
    return q;
}

} // namespace slideio_processor_python
