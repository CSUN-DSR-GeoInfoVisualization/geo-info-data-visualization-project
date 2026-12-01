"""D38 (2026-11-30): years since the point last burned, from mapped fire perimeters (CAL FIRE FRAP + NIFC
InterAgency history, via the cached /api/history/perimeters files, 1950 onward).

Only fires from EARLIER calendar years count: a FIRMS row can be days into its own fire, whose perimeter
would otherwise read as "burned 0 years ago" (leakage). A point with no mapped fire since 1950 gets a
FIXED 100 years. (2026-11-30: row_year - 1949 was used first and leaked the calendar year into ~82 % of
rows, so the models learned the year trend, not burn history; D38/D38b were invalid.)
"""
import glob
import json
import os

import numpy as np
import pandas as pd

FIRST_YEAR = 1950
NEVER = 100.0  # no mapped fire since 1950: a constant, so the value never encodes the calendar year
_CACHE = {}


def _perimeters(cache_dir):
    if cache_dir in _CACHE:
        return _CACHE[cache_dir]
    from shapely import STRtree
    from shapely.geometry import shape
    geoms, years = [], []
    for f in sorted(glob.glob(os.path.join(cache_dir, "perimeters_*.json"))):
        y = int(os.path.basename(f)[11:15])
        if y < FIRST_YEAR:
            continue
        for feat in json.load(open(f)):
            g = feat.get("geometry")
            if not g:
                continue
            try:
                geoms.append(shape(g)); years.append(y)
            except Exception:  # a malformed polygon is skipped, never guessed
                continue
    _CACHE[cache_dir] = (STRtree(geoms), np.array(years))
    return _CACHE[cache_dir]


def years_since_fire(df, cache_dir="/home/cohedo/firescope_backfill/perimeter_cache"):
    from shapely import points
    tree, years = _perimeters(cache_dir)
    row_year = pd.to_numeric(df["acq_date"].astype(str).str[:4], errors="coerce").values
    pts = points(df["lon"].astype(float).values, df["lat"].astype(float).values)
    pi, gi = tree.query(pts, predicate="intersects")
    last = np.full(len(df), -1)
    yr = years[gi]
    ok = yr < row_year[pi]  # earlier calendar years only
    np.maximum.at(last, pi[ok], yr[ok])
    out = np.where(last > 0, row_year - last, NEVER).astype(float)
    out[np.isnan(row_year)] = np.nan
    return out
