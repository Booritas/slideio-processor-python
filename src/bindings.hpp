#pragma once

#include <pybind11/pybind11.h>

#include <slideio/processor/core/geometry.hpp>

#include <exception>
#include <utility>
#include <vector>

namespace py = pybind11;

/// One ring of a polygon outside the library: its points and whether it is a hole.
using Ring = std::pair<std::vector<slideio::processor::Point64>, bool>;

/// The rings of a polygon, copied. Needs no GIL.
std::vector<Ring> ringsOf(const slideio::processor::Polygon& polygon);
/// The rings as a list of (int64 array of shape (n, 2), hole). Call with the GIL held.
py::list ringsToPython(const std::vector<Ring>& rings);

/// Registers the translator from native exceptions to slideio_processor.errors.
void bindErrors(py::module_& m);
/// Binds PipelineFile and ExportSpec as _PipelineFile and _ExportSpec.
void bindPipelineFile(py::module_& m);
/// Binds SlideRun and CancellationSource as _SlideRun and _CancellationSource.
void bindRun(py::module_& m);
/// Binds the registration of Python operations and the catalog queries.
void bindOperations(py::module_& m);
/// Binds Configuration as _Configuration, its builder and the two logging routes.
void bindConfiguration(py::module_& m);
/// Binds Workspace as _Workspace, with its layers and rasters by name.
void bindWorkspace(py::module_& m);
/// Binds PipelineSpec as _PipelineSpec and the stage registry of a _Workspace, by name.
void bindStages(py::module_& m);
/// Binds object queries of a _Workspace by name: _query, _Cursor, _count, _get, _measurement_names.
void bindObjects(py::module_& m);
/// Binds _summarise, _score_summary and _layer_names: summaries of a _Workspace's objects by name.
void bindAggregates(py::module_& m);
/// Binds _export: one export of a _Workspace through the library's writeExport.
void bindExports(py::module_& m);

/// Sets the current Python error for a native exception that is not a pybind11 one, as the
/// module's exception translator does: a ProcessorError by its code, anything else as an
/// InternalError whose message does not echo what(). Call with the GIL held.
void setNativeError(std::exception_ptr p);
