"""v3.11c lightning risk known by morning (2026-12-02, lessons 21-22): two independent, live sources, 2003+.

A. spc_category: NOAA SPC Day-1 categorical outlook at the point, from the latest Day-1 product issued before
   14:00 UTC (06:00 PST morning build) of the scored day (scripts_local/spc_backfill.py, IEM archive). 0 = no
   thunderstorm area, 1 TSTM, 2 MRGL, 3 SLGT, 4 ENH, 5 MDT, 6 HIGH. A day with no polygon is 0: summer months have
   an outlook every day (31/31 checked), so a missing day is "no thunder forecast", not a missing product.
B. prior_thunder: share of thunder-capable ASOS stations (ml/thunder.py rule) within 50 km that reported thunder
   on any of the 3 UTC days BEFORE the scored day (holdover ignitions); NaN if none reported.
"""
import datetime as dt
import glob

import numpy as np
import pandas as pd
from shapely import contains_xy, wkt

from ml import thunder

SPC = "/home/cohedo/firescope_backfill/spc_daily"
LEVEL = {"TSTM": 1, "MRGL": 2, "SLGT": 3, "ENH": 4, "MDT": 5, "HIGH": 6}
_S: dict = {}


def _spc():
    if "d" not in _S:
        t = pd.concat([pd.read_csv(f) for f in glob.glob(f"{SPC}/*.csv")], ignore_index=True)
        t = t[t["threshold"].isin(LEVEL.keys())]
        _S["d"] = {d: [(LEVEL[r.threshold], wkt.loads(r.wkt)) for r in g.itertuples()] for d, g in t.groupby("date")}
        _S["first"] = min(f[-11:-4] for f in glob.glob(f"{SPC}/*.csv"))
    return _S["d"], _S["first"]


def spc_category(rows):
    polys, first = _spc()
    lat, lon = rows["lat"].astype(float).values, rows["lon"].astype(float).values
    day = rows["acq_date"].astype(str).str[:10].values
    out = np.where(day >= f"{first}-01", 0.0, np.nan)  # before the archive starts: unknown
    for d in np.unique(day):
        idx = np.flatnonzero(day == d)
        for lvl, g in polys.get(d, []):
            inside = contains_xy(g, lon[idx], lat[idx])
            out[idx[inside]] = np.maximum(out[idx[inside]], lvl)
    return out


def prior_thunder(rows, days=3, km=50.0):
    best = np.full(len(rows), np.nan)
    base = pd.to_datetime(rows["acq_date"].astype(str).str[:10])
    for k in range(1, days + 1):
        shifted = rows[["lat", "lon"]].copy()
        shifted["acq_date"] = (base - dt.timedelta(days=k)).dt.strftime("%Y-%m-%d").values
        v = thunder.station_thunder(shifted, km=km)
        best = np.where(np.isnan(best), v, np.where(np.isnan(v), best, np.maximum(best, v)))
    return best
