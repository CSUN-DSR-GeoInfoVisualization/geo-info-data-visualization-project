"""Dissolve the risk maps' county boundaries (frontend/src/Data/california-counties.json)
into one California outline for the History 3D view.

  python scripts/build_california_outline.py   # needs shapely
"""
import json
import os

import shapely
from shapely.geometry import mapping, shape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "frontend", "src", "Data", "california-counties.json")
OUT = os.path.join(ROOT, "frontend", "src", "Data", "california-outline.json")

counties = json.load(open(SRC))["features"]
state = shapely.union_all([shape(f["geometry"]).buffer(0) for f in counties])
state = state.simplify(0.002, preserve_topology=True)  # ~200 m: invisible at state zoom, small file
# Outline only: exterior rings as lines (islands included), no interior holes.
polys = getattr(state, "geoms", [state])
lines = [[[round(x, 4), round(y, 4)] for x, y in p.exterior.coords] for p in polys if p.area > 1e-5]
out = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"name": "California"},
       "geometry": {"type": "MultiLineString", "coordinates": lines}}]}
json.dump(out, open(OUT, "w"), separators=(",", ":"))
print(f"{len(lines)} rings, {sum(len(l) for l in lines)} points, {os.path.getsize(OUT)} bytes -> {OUT}")
