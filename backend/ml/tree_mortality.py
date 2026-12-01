"""D43b (2026-12-01): second tree-mortality source. USFS Insect & Disease Survey (aerial) mortality polygons,
California, from the open EDW service, which holds 2021+ only (scripts/ids_fetch.py). Share of the
1 km around each point covered by mortality mapped in the 5 years BEFORE the row's year (years the survey has
not published, i.e. 0 polygons, are left out; if none of the window is published the value is blank).
Computed in California Albers (EPSG:3310) metres."""
import glob
import json
import os

import numpy as np
import pandas as pd

_CACHE = {}


def _years(ids_dir):
    if ids_dir in _CACHE:
        return _CACHE[ids_dir]
    from pyproj import Transformer
    from shapely import STRtree, transform
    from shapely.geometry import shape
    from shapely.ops import unary_union
    tf = Transformer.from_crs(4326, 3310, always_xy=True)
    out = {}
    for f in sorted(glob.glob(os.path.join(ids_dir, "ids_mortality_*.geojson"))):
        y = int(os.path.basename(f)[14:18])
        geoms = []
        for ft in json.load(open(f))["features"]:
            try:
                g = shape(ft["geometry"])
            except Exception:  # malformed polygon: skipped, never guessed
                continue
            geoms.append(transform(g, lambda xy: np.column_stack(tf.transform(xy[:, 0], xy[:, 1]))))
        if geoms:  # 0 polygons = survey not published yet, not "no mortality"
            g = [x.buffer(0) for x in geoms]
            out[y] = (STRtree(g), g)
    _CACHE[ids_dir] = out
    return out


def ids_share(df, ids_dir="/home/cohedo/firescope_backfill/ids", km=1.0):
    from pyproj import Transformer
    from shapely import Point
    from shapely.ops import unary_union
    yrs = _years(ids_dir)
    tf = Transformer.from_crs(4326, 3310, always_xy=True)
    x, y = tf.transform(df["lon"].astype(float).values, df["lat"].astype(float).values)
    row_year = pd.to_numeric(df["acq_date"].astype(str).str[:4], errors="coerce").values
    out = np.full(len(df), np.nan)
    for i in range(len(df)):
        win = [yy for yy in range(int(row_year[i]) - 5, int(row_year[i])) if yy in yrs] if not np.isnan(row_year[i]) else []
        if not win:
            continue
        c = Point(x[i], y[i]).buffer(km * 1000, 32)
        parts = []
        for yy in win:
            tree, geoms = yrs[yy]
            parts += [geoms[j].intersection(c) for j in tree.query(c, predicate="intersects")]
        out[i] = (unary_union(parts).area / c.area) if parts else 0.0
    return out
