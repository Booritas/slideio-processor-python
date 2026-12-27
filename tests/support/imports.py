"""Writes the files import stages read: QuPath-shaped GeoJSON and single-channel label masks."""
import json

import numpy
from PIL import Image


def square(x, y, size=10, classification=None, measurements=None):
    """A Feature: the square [x, x+size) x [y, y+size); classification a QuPath class name."""
    ring = [[x, y], [x + size, y], [x + size, y + size], [x, y + size], [x, y]]
    properties = {}
    if classification is not None:
        properties["objectType"] = "annotation"
        properties["classification"] = {"name": classification, "color": [200, 0, 0]}
    for name, value in (measurements or {}).items():
        properties[f"measurements.{name}"] = value   # the importer reads "measurements.<name>" properties
    return {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [ring]}, "properties": properties}


def point_feature():
    """A Feature the importer skips: a Point."""
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [5, 5]}, "properties": {}}


def write_geojson(path, features):
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"type": "FeatureCollection", "features": list(features)}, f)
    return path


def write_label_mask(path, values):
    """values: a (height, width) uint8 array, 0 background; written as an uncompressed
    single-channel TIFF. Pillow omits SamplesPerPixel (277) for one channel; SlideIO wheels
    published from 2026-12-27 on read that as one channel. The tag is still written, for older
    wheels, though it is no longer required."""
    image = Image.fromarray(numpy.ascontiguousarray(values, dtype=numpy.uint8))
    image.save(path, compression=None, tiffinfo={277: 1})
    return path
