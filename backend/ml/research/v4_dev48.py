"""v4.0-dev.48 RESEARCH (registry D.au, pre-registered 2026-12-09 09:14 PST before scoring): frozen dev.31 + spc_fw_wind =
the NOAA SPC Day-1 fire-weather outlook's wind/low-humidity category at the place (0 none, 1 Elevated, 2 Critical,
3 Extremely Critical), from the latest product issued before 13:00 UTC (known by 06:00 Pacific all year); blank before
2006 (archive start). Day and growth parts, rising."""
import glob

import numpy as np
import pandas as pd
from shapely import wkt
from shapely import contains_xy

import ml.v4_dev31 as base  # first: it sets V317 before ml.v314 is imported
from ml.thunder_risk import SPC_FW

base.EXTRA = list(base.EXTRA) + [("spc_fw_wind", 1)]
base.PARTS = {**base.PARTS, "spc_fw_wind": ("day", "growth")}
LEVEL = {"ELEV": 1, "CRIT": 2, "EXTM": 3}
_P: dict = {}
_night = base.with_night


def _polys():
    if not _P:
        t = pd.concat([pd.read_csv(f, dtype={"prodiss": str}) for f in glob.glob(f"{SPC_FW}/*.csv")], ignore_index=True)
        t = t[t["prodiss"].str.len().ge(12) & (t["prodiss"].str[8:10].astype(int) < 13)]  # issued before 13:00 UTC
        t = t[t["prodiss"] == t.groupby("date")["prodiss"].transform("max")]  # latest qualifying product of the day
        _P["d"] = {d: [(LEVEL[r.threshold], wkt.loads(r.wkt)) for r in g.itertuples() if r.threshold in LEVEL]
                   for d, g in t.groupby("date")}
        _P["days"] = set(t["date"])
    return _P


def spc_fw_wind(rows):
    P = _polys()
    lat, lon = rows["lat"].astype(float).values, rows["lon"].astype(float).values
    day = rows["acq_date"].astype(str).str[:10].values
    out = np.where((day >= "2006-01-01") & np.isin(day, list(P["days"])), 0.0, np.nan)  # no product that day: blank
    for d in np.unique(day[~np.isnan(out)]):
        idx = np.flatnonzero(day == d)
        for lvl, g in P["d"].get(d, []):
            inside = contains_xy(g, lon[idx], lat[idx])
            out[idx[inside]] = np.maximum(out[idx[inside]], lvl)
    return out


def with_night(rows):
    rows = _night(rows)
    return rows.assign(spc_fw_wind=spc_fw_wind(rows))


base.with_night = with_night
fit = base.fit
