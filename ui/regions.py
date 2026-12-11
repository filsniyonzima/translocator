"""
Operating areas: real administrative boundaries (see regions/README.md for
sources). Used to decide whether an estimated transmitter position lies in an
area we operate in. Add an area by adding a Feature to operating_areas.geojson.
"""
import json
import os

_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "regions", "operating_areas.geojson")
_CACHE = None


def load():
    global _CACHE
    if _CACHE is None:
        with open(_PATH, "r", encoding="utf-8") as f:
            _CACHE = json.load(f)
    return _CACHE


def _polygons(geom):
    if geom["type"] == "Polygon":
        return [geom["coordinates"]]
    if geom["type"] == "MultiPolygon":
        return geom["coordinates"]
    return []


def _in_ring(lon, lat, ring):
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def contains(feature, lat, lon):
    for poly in _polygons(feature["geometry"]):
        if _in_ring(lon, lat, poly[0]) and not any(_in_ring(lon, lat, h) for h in poly[1:]):
            return True
    return False


def find(lat, lon):
    """Returns the area id containing (lat, lon), or None."""
    for f in load()["features"]:
        if contains(f, lat, lon):
            return f["properties"]["id"]
    return None


def by_id(area_id):
    return next((f for f in load()["features"] if f["properties"]["id"] == area_id), None)


def summary():
    out = []
    for f in load()["features"]:
        lons, lats = [], []
        for poly in _polygons(f["geometry"]):
            for lon, lat in poly[0]:
                lons.append(lon)
                lats.append(lat)
        p = f["properties"]
        out.append({"id": p["id"], "name": p["name"], "country": p["country"],
                    "source": p["source"], "bbox": [min(lats), min(lons), max(lats), max(lons)]})
    return out
