"""v4.0-dev.53 RESEARCH (registry D.bk, pre-registered 2026-12-10 before the input was built): frozen dev.31 +
lfmc_anom (live fuel moisture anomaly from Globe-LFMC 2.0 site samples, CC0) in the DAY part, falling.
lfmc_anom = mean over sites within 60 km of (latest sample per site-species in the 35 days before the day) minus that
site-species' same-month mean; blank where no sample (the source ends 2023-01)."""
import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

import ml.v4_dev31 as base  # first: it sets V317 before ml.v314 is imported

base.EXTRA = list(base.EXTRA) + [("lfmc_anom", -1)]
base.PARTS = {**base.PARTS, "lfmc_anom": ("day",)}
PKL = "/home/cohedo/firescope_backfill/lfmc_globe2/globe_lfmc_2.0.pkl"
_S: dict = {}
_night = base.with_night


def _samples():
    if not _S:
        d = pd.read_pickle(PKL)
        d = d[d["Country"].astype(str).str.contains("United States|USA", case=False)
              & d["State/Region"].astype(str).str.contains("CA|California")]
        s = pd.DataFrame({"lat": pd.to_numeric(d["Latitude (WGS84, EPSG:4326)"], errors="coerce"),
                          "lon": pd.to_numeric(d["Longitude (WGS84, EPSG:4326)"], errors="coerce"),
                          "date": pd.to_datetime(d["Sampling date (YYYYMMDD)"], errors="coerce"),
                          "key": d["Site name"].astype(str) + "|" + d["Species collected"].astype(str),
                          "v": pd.to_numeric(d["LFMC value (%)"], errors="coerce")}).dropna()
        s = s.groupby(["key", "date"], as_index=False).agg(lat=("lat", "first"), lon=("lon", "first"), v=("v", "mean"))
        s["anom"] = s.v - s.groupby([s.key, s.date.dt.month]).v.transform("mean")
        _S["s"] = s.sort_values("date")
    return _S["s"]


def lfmc_anom(rows):
    s = _samples()
    day = pd.to_datetime(rows["acq_date"].astype(str).str[:10]).values
    lat, lon = rows["lat"].astype(float).values, rows["lon"].astype(float).values
    out = np.full(len(rows), np.nan)
    for d in np.unique(day):
        w = s[(s.date < d) & (s.date >= d - np.timedelta64(35, "D"))].drop_duplicates("key", keep="last")
        if w.empty:
            continue
        idx = np.flatnonzero(day == d)
        k = 111.0 * np.cos(np.radians(37.0))
        tree = cKDTree(np.c_[w.lat.values * 111.0, w.lon.values * k])
        a = w.anom.values
        for i, js in zip(idx, tree.query_ball_point(np.c_[lat[idx] * 111.0, lon[idx] * k], r=60.0)):
            if js:
                out[i] = a[js].mean()
    return out


def with_night(rows):
    rows = _night(rows)
    return rows.assign(lfmc_anom=lfmc_anom(rows))


base.with_night = with_night
fit = base.fit
