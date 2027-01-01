// Workspace: _Workspace (the library's Workspace, shared), its five ways to open, and its
// layers and rasters by name, the samples of a raster, and its JSON summary. Every call that
// reaches the library runs with the GIL released; Python objects are read before and built
// after.
#include "bindings.hpp"
#include "python_runtime.hpp"

#include <pybind11/numpy.h>
#include <pybind11/stl.h>

#include <slideio/processor/config/configuration.hpp>
#include <slideio/processor/core/block_view.hpp>
#include <slideio/processor/core/data_type.hpp>
#include <slideio/processor/core/error.hpp>
#include <slideio/processor/core/flow.hpp>
#include <slideio/processor/core/geometry.hpp>
#include <slideio/processor/core/ids.hpp>
#include <slideio/processor/run/workspace_summary.hpp>
#include <slideio/processor/storage/geojson_import.hpp>
#include <slideio/processor/storage/layer_registry.hpp>
#include <slideio/processor/storage/object_store.hpp>
#include <slideio/processor/storage/raster_store.hpp>
#include <slideio/processor/storage/store.hpp>
#include <slideio/processor/workspace/layer_lifecycle.hpp>
#include <slideio/processor/workspace/workspace.hpp>

#include <slideio/slideio/scene.hpp>

#include <cmath>
#include <cstdint>
#include <cstdio>
#include <memory>
#include <optional>
#include <string>
#include <tuple>
#include <utility>
#include <vector>

namespace {

namespace sp = slideio::processor;
using slideio_processor_python::numpyName;
using ScenePointer = std::shared_ptr<slideio::Scene>;
using WorkspaceHolder = std::shared_ptr<sp::Workspace>;

constexpr const char* kCapsuleName = "slideio.Scene";

[[noreturn]] void refuse(const std::string& text) {
    throw sp::InvalidArgumentError(("Workspace: " + text).c_str());
}

// The scene a slideio.Scene._native_handle() capsule carries. The capsule owns a heap
// std::shared_ptr<slideio::Scene> and frees it itself: the pointer is copied, never moved
// or freed. Call with the GIL held.
ScenePointer sceneOf(const py::object& capsule) {
    if (!PyCapsule_IsValid(capsule.ptr(), kCapsuleName)) refuse("the slide must be a path or a slideio.Scene");
    auto* held = static_cast<ScenePointer*>(PyCapsule_GetPointer(capsule.ptr(), kCapsuleName));
    if (held == nullptr || !*held) refuse("the slide must be a path or a slideio.Scene");
    return *held;
}

sp::LayerId findLayer(sp::LayerRegistry& layers, const std::string& name) {
    sp::LayerId id;
    if (!layers.find(name.c_str(), id)) refuse("no layer named '" + name + "'");
    return id;
}

struct LayerRow {
    std::string name;
    int32_t kind;
    std::optional<std::string> parent;
    bool dropped;
    int64_t objects;
};

struct RasterRow {
    std::string name;
    sp::DataType type;
    int32_t planes;
    bool populated;
};

std::vector<LayerRow> layerRows(sp::Workspace& workspace) {
    sp::LayerRegistry& layers = workspace.layers();
    sp::ObjectStore& objects = workspace.store()->objects();
    const sp::LayerId pixel = layers.pixelLayer();
    std::vector<LayerRow> rows;
    const int32_t count = layers.count();
    for (int32_t i = 0; i < count; ++i) {
        const sp::LayerId id = layers.at(i);
        if (id == pixel) continue;
        LayerRow row{layers.name(id), static_cast<int32_t>(layers.kind(id)), std::nullopt, layers.isDropped(id),
                     objects.objectCountInLayer(id)};
        if (layers.kind(id) == sp::LayerKind::Semantic) {
            const sp::LayerId parent = layers.parent(id);
            if (parent.isValid() && parent != pixel) row.parent = std::string(layers.name(parent));
        }
        rows.push_back(std::move(row));
    }
    return rows;
}

// Declares a layer, or accepts one that exists with the same kind and parent, as SlideRun
// does for a pipeline file's layers. parent is empty for the pixel layer.
void declareLayer(sp::Workspace& workspace, const std::string& name, sp::LayerKind kind,
                  const std::optional<std::string>& parentName) {
    sp::LayerRegistry& layers = workspace.layers();
    sp::LayerId parent = layers.pixelLayer();
    if (parentName && !layers.find(parentName->c_str(), parent)) {
        refuse("the parent '" + *parentName + "' of layer '" + name + "' is not declared");
    }
    sp::LayerId existing;
    if (layers.find(name.c_str(), existing)) {
        const bool same = layers.kind(existing) == kind &&
                          (kind == sp::LayerKind::Primitive || layers.parent(existing) == parent);
        if (!same) refuse("the workspace has a layer '" + name + "' of another kind or parent");
        return;
    }
    if (kind == sp::LayerKind::Semantic) {
        workspace.layerLifecycle().declareSemantic(name.c_str(), parent);
    } else {
        workspace.layerLifecycle().declarePrimitive(name.c_str());
    }
}

void dropLayer(sp::Workspace& workspace, const std::string& name) {
    sp::LayerRegistry& layers = workspace.layers();
    const sp::LayerId id = findLayer(layers, name);
    if (layers.kind(id) != sp::LayerKind::Primitive) {
        refuse("layer '" + name + "' is semantic; only a primitive layer can be dropped");
    }
    workspace.layerLifecycle().drop(id);
}

sp::DataType dataTypeOf(const std::string& numpy) {
    for (int32_t i = static_cast<int32_t>(sp::DataType::Byte); i <= static_cast<int32_t>(sp::DataType::Float64);
         ++i) {
        const auto type = static_cast<sp::DataType>(i);
        if (numpy == numpyName(type)) return type;
    }
    refuse("the dtype '" + numpy + "' is not a raster sample type");
}

std::vector<RasterRow> rasterRows(sp::Workspace& workspace) {
    sp::RasterRegistry& rasters = workspace.store()->rasters();
    std::vector<RasterRow> rows;
    const int32_t count = rasters.count();
    for (int32_t i = 0; i < count; ++i) {
        const sp::RasterId id = rasters.at(i);
        rows.push_back(
            RasterRow{rasters.name(id), rasters.planeType(id), rasters.planeCount(id), rasters.isPopulated(id)});
    }
    return rows;
}

// Declares a raster, or accepts one that exists with the same type and plane count, as
// SlideRun does.
void declareRaster(sp::Workspace& workspace, const std::string& name, sp::DataType type, int32_t planes) {
    sp::RasterRegistry& rasters = workspace.store()->rasters();
    sp::RasterId existing;
    if (rasters.find(name.c_str(), existing)) {
        if (rasters.planeType(existing) != type || rasters.planeCount(existing) != planes) {
            refuse("the workspace has a raster '" + name + "' of another type or plane count");
        }
        return;
    }
    rasters.declare(sp::RasterDeclaration(name.c_str(), type, planes));
}

// The scene's width and height in level-0 pixels. getRect()'s x and y, which place the scene
// in its slide, are left out: objects and raster tiles are relative to the scene, whose origin
// is (0, 0) (the library's RuleContext::sceneRect() ruling, library commit 5b02f0b).
std::pair<int64_t, int64_t> sceneSize(sp::Workspace& workspace) {
    const ScenePointer scene = workspace.scene();
    if (!scene) throw sp::IoError("Workspace: the workspace is closed");
    const std::tuple<int, int, int, int> rect = scene->getRect();
    return {std::get<2>(rect), std::get<3>(rect)};
}

// Where a raster is read along one axis: whole level-0 pixels [begin, end) and the samples over
// them. Doubles, so that no rectangle overflows before its size is checked.
struct GridSpan {
    double begin;
    double end;
    double samples;
};

// Whether `value` is an integer but for rounding error. A stored scale is a quotient of
// integers, so W / (W / n) can land just above n, and n * (W / n) just above W. The library's
// raster reader uses the same tolerance to choose a page.
bool isNearInteger(double value) {
    return std::abs(value - std::round(value)) <= 1e-9 * std::abs(value);
}

double gridFloor(double value) { return isNearInteger(value) ? std::round(value) : std::floor(value); }

double gridCeil(double value) { return isNearInteger(value) ? std::round(value) : std::ceil(value); }

// Rounds [first, last) outward to the raster's grid of `scale` pixels per sample. The samples
// are counted by grid index: the ends, rounded to whole pixels, can span a fraction more.
GridSpan gridSpan(double first, double last, double scale) {
    const double firstCell = gridFloor(first / scale);
    const double lastCell = gridCeil(last / scale);
    return {gridFloor(firstCell * scale), gridCeil(lastCell * scale), lastCell - firstCell};
}

GridSpan gridSpan(int64_t from, int64_t length, double scale) {
    const double first = static_cast<double>(from);
    return gridSpan(first, first + static_cast<double>(length), scale);
}

// Whether a span's ends are integers a double holds exactly.
bool isExact(const GridSpan& span) {
    constexpr double kLimit = 9007199254740992.0;  // 2^53
    return span.begin >= -kLimit && span.end <= kLimit;
}

struct RasterRead {
    sp::RasterId id;
    sp::DataType type;
    int32_t planes;
    int64_t rows;
    int64_t columns;
    sp::Rect64 rect;
    double scale;
};

// Plans the read of raster `name` over `rect`, refusing it before anything is allocated.
RasterRead planRead(sp::Workspace& workspace, const std::string& name, const sp::Rect64& rect) {
    const sp::RasterRegistry& rasters = workspace.store()->rasters();
    sp::RasterId id;
    if (!rasters.find(name.c_str(), id)) refuse("the workspace has no raster '" + name + "'");
    if (!rasters.isPopulated(id)) refuse("the raster '" + name + "' has not been written");
    const sp::DataType type = rasters.planeType(id);
    const int32_t planes = rasters.planeCount(id);
    const double scale = rasters.writtenScale(id);
    const GridSpan x = gridSpan(rect.x, rect.width, scale);
    const GridSpan y = gridSpan(rect.y, rect.height, scale);
    if (!isExact(x) || !isExact(y)) refuse("the rectangle to read the raster '" + name + "' over is out of range");
    const double bytes = y.samples * x.samples * planes * static_cast<double>(sp::dataTypeSizeBytes(type));
    const int64_t ceiling = workspace.configuration().memoryCeilingBytes();
    if (bytes > static_cast<double>(ceiling)) {
        char needed[64];
        std::snprintf(needed, sizeof(needed), "%.0f", bytes);
        refuse("reading the raster '" + name + "' needs " + needed + " bytes; the memory ceiling is " +
               std::to_string(ceiling) + " bytes");
    }
    const auto left = static_cast<int64_t>(x.begin);
    const auto top = static_cast<int64_t>(y.begin);
    return RasterRead{id,
                      type,
                      planes,
                      static_cast<int64_t>(y.samples),
                      static_cast<int64_t>(x.samples),
                      sp::Rect64{left, top, static_cast<int64_t>(x.end) - left, static_cast<int64_t>(y.end) - top},
                      scale};
}

// Reads the planned samples into `data`, planes x rows x columns without gaps. Needs no GIL.
void readSamples(sp::Workspace& workspace, const RasterRead& read, char* data) {
    const int64_t rowBytes = read.columns * static_cast<int64_t>(sp::dataTypeSizeBytes(read.type));
    std::vector<sp::BlockPlane> planes;
    planes.reserve(static_cast<size_t>(read.planes));
    for (int32_t p = 0; p < read.planes; ++p) {
        planes.push_back(sp::BlockPlane{data + p * read.rows * rowBytes, read.type, rowBytes, p});
    }
    sp::BlockView view(read.columns, read.rows, read.rect, 0, planes.data(), read.planes);
    workspace.store()->rasters().sourceFor(read.id)->fillTile(view);
}

// A workspace over the overload with or without a pixel size override (the library has a
// sibling overload per writable create/open, not a std::optional). The value is validated by
// Python first; the library refuses a bad one too.
template <typename... Args>
sp::WorkspacePtr createWith(const std::optional<double>& pixelSize, Args&&... args) {
    if (pixelSize) return sp::Workspace::create(std::forward<Args>(args)..., *pixelSize);
    return sp::Workspace::create(std::forward<Args>(args)...);
}

template <typename... Args>
sp::WorkspacePtr openWith(const std::optional<double>& pixelSize, Args&&... args) {
    if (pixelSize) return sp::Workspace::open(std::forward<Args>(args)..., *pixelSize);
    return sp::Workspace::open(std::forward<Args>(args)...);
}

// The holder Python keeps. It shares ownership of the library's workspace and, when it is
// the last owner, drops it with the GIL released: ~Workspace closes the store and waits on
// library locks, which must never happen with the GIL held (a worker thread logging through
// the Python sink would deadlock). The deleter may run on a thread without the GIL (a C++
// thread dropping the last copy), so it releases the GIL only when this thread holds it.
WorkspaceHolder holderOf(sp::WorkspacePtr workspace) {
    sp::Workspace* raw = workspace.get();
    return WorkspaceHolder(raw, [owned = std::move(workspace)](sp::Workspace*) mutable {
        if (Py_IsInitialized() != 0 && PyGILState_Check() != 0) {
            py::gil_scoped_release release;
            owned.reset();
        } else {
            owned.reset();
        }
    });
}

} // namespace

void bindWorkspace(py::module_& m) {
    using Release = py::call_guard<py::gil_scoped_release>;

    m.def(
        "_roi_from_geojson",
        [](const std::string& path) {
            std::vector<Ring> rings;
            {
                py::gil_scoped_release release;
                rings = ringsOf(sp::importRoiPolygon(path.c_str()));
            }
            return ringsToPython(rings);
        },
        py::arg("path"));

    // read_raster's rounding along one axis, for the tests: (x0, x1, count) of [begin, end).
    m.def(
        "_grid_span",
        [](int64_t begin, int64_t end, double scale) {
            if (!(scale > 0.0) || !std::isfinite(scale) || end <= begin) {
                refuse("a grid span needs begin < end and a scale above 0");
            }
            const GridSpan span = gridSpan(static_cast<double>(begin), static_cast<double>(end), scale);
            if (!isExact(span) || span.samples > 9007199254740992.0) refuse("the grid span is out of range");
            return py::make_tuple(static_cast<int64_t>(span.begin), static_cast<int64_t>(span.end),
                                  static_cast<int64_t>(span.samples));
        },
        py::arg("begin"), py::arg("end"), py::arg("scale"));

    py::class_<sp::Workspace, WorkspaceHolder>(m, "_Workspace")
        .def_static(
            "create_from_path",
            [](const std::string& path, const std::string& slidePath, int32_t scene,
               const sp::Configuration& configuration, const std::optional<double>& pixelSize) {
                return holderOf(createWith(pixelSize, path.c_str(), slidePath.c_str(), scene, configuration));
            },
            py::arg("path"), py::arg("slide_path"), py::arg("scene"), py::arg("configuration"),
            py::arg("pixel_size"), Release())
        .def_static(
            "create_from_scene",
            [](const std::string& path, const py::object& capsule, const std::string& slidePath, int32_t scene,
               const sp::Configuration& configuration, const std::optional<double>& pixelSize) {
                ScenePointer pointer = sceneOf(capsule);
                py::gil_scoped_release release;
                return holderOf(createWith(pixelSize, path.c_str(), std::move(pointer), slidePath.c_str(), scene,
                                           configuration));
            },
            py::arg("path"), py::arg("capsule"), py::arg("slide_path"), py::arg("scene"), py::arg("configuration"),
            py::arg("pixel_size"))
        .def_static(
            "open",
            [](const std::string& path, const sp::Configuration& configuration,
               const std::optional<double>& pixelSize) {
                return holderOf(openWith(pixelSize, path.c_str(), configuration));
            },
            py::arg("path"), py::arg("configuration"), py::arg("pixel_size"), Release())
        .def_static(
            "open_with_scene",
            [](const std::string& path, const py::object& capsule, int32_t scene,
               const sp::Configuration& configuration, const std::optional<double>& pixelSize) {
                ScenePointer pointer = sceneOf(capsule);
                py::gil_scoped_release release;
                return holderOf(openWith(pixelSize, path.c_str(), std::move(pointer), scene, configuration));
            },
            py::arg("path"), py::arg("capsule"), py::arg("scene"), py::arg("configuration"), py::arg("pixel_size"))
        .def_static(
            "open_read_only",
            [](const std::string& path, const sp::Configuration& configuration) {
                return holderOf(sp::Workspace::openReadOnly(path.c_str(), configuration));
            },
            py::arg("path"), py::arg("configuration"), Release())
        .def("path", [](sp::Workspace& self) { return std::string(self.path()); }, Release())
        .def("slide_path", [](sp::Workspace& self) { return std::string(self.slidePath()); }, Release())
        .def("scene_index", &sp::Workspace::sceneIndex, Release())
        .def("is_read_only", &sp::Workspace::isReadOnly, Release())
        .def("close", &sp::Workspace::close, Release())
        .def("pixel_size_um", &sp::Workspace::pixelSizeMicrons, Release())
        .def("pixel_size_overridden", &sp::Workspace::pixelSizeOverridden, Release())
        .def("clear_pixel_size", &sp::Workspace::clearPixelSize, Release())
        .def("layers",
             [](sp::Workspace& self) {
                 std::vector<LayerRow> rows;
                 {
                     py::gil_scoped_release release;
                     rows = layerRows(self);
                 }
                 py::list out;
                 for (const LayerRow& row : rows) {
                     out.append(py::make_tuple(row.name, row.kind,
                                               row.parent ? py::object(py::str(*row.parent)) : py::object(py::none()),
                                               row.dropped, row.objects));
                 }
                 return out;
             })
        .def(
            "declare_layer",
            [](sp::Workspace& self, const std::string& name, const std::optional<std::string>& parent) {
                declareLayer(self, name, sp::LayerKind::Semantic, parent);
            },
            py::arg("name"), py::arg("parent"), Release())
        .def(
            "declare_primitive_layer",
            [](sp::Workspace& self, const std::string& name) {
                declareLayer(self, name, sp::LayerKind::Primitive, std::nullopt);
            },
            py::arg("name"), Release())
        .def("drop_layer", &dropLayer, py::arg("name"), Release())
        .def("rasters",
             [](sp::Workspace& self) {
                 std::vector<RasterRow> rows;
                 {
                     py::gil_scoped_release release;
                     rows = rasterRows(self);
                 }
                 py::list out;
                 for (const RasterRow& row : rows) {
                     out.append(py::make_tuple(row.name, std::string(numpyName(row.type)), row.planes, row.populated));
                 }
                 return out;
             })
        .def(
            "declare_raster",
            [](sp::Workspace& self, const std::string& name, const std::string& dtype, int32_t planes) {
                declareRaster(self, name, dataTypeOf(dtype), planes);
            },
            py::arg("name"), py::arg("dtype"), py::arg("planes"), Release())
        .def("scene_size", &sceneSize, Release())
        // (samples of shape (planes, rows, columns), x, y, width, height, scale)
        .def(
            "read_raster",
            [](sp::Workspace& self, const std::string& name, int64_t x, int64_t y, int64_t width, int64_t height) {
                RasterRead read{};
                {
                    py::gil_scoped_release release;
                    read = planRead(self, name, sp::Rect64{x, y, width, height});
                }
                py::array samples(py::dtype(numpyName(read.type)),
                                  std::vector<py::ssize_t>{static_cast<py::ssize_t>(read.planes),
                                                           static_cast<py::ssize_t>(read.rows),
                                                           static_cast<py::ssize_t>(read.columns)});
                auto* data = static_cast<char*>(samples.mutable_data());
                {
                    py::gil_scoped_release release;
                    readSamples(self, read, data);
                }
                return py::make_tuple(samples, read.rect.x, read.rect.y, read.rect.width, read.rect.height,
                                      read.scale);
            },
            py::arg("name"), py::arg("x"), py::arg("y"), py::arg("width"), py::arg("height"))
        .def(
            "describe",
            [](sp::Workspace& self) {
                return slideio_processor_python::readLibraryText([&self](char* buffer, int32_t capacity) {
                    return sp::describeWorkspace(self, buffer, capacity);
                });
            },
            Release());
}
