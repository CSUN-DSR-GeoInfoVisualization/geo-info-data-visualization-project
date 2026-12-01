"""D44 (2026-11-30): coastal sea-surface temperature anomaly. NOAA OISST v2.1 daily 0.25 deg (ERDDAP
ncdcOisst21Agg_LonPM180), California box 2000-2025 in ~/firescope_backfill/sst/. Each row gets the anomaly
(deg C vs the same cell's mean for that calendar month over the PREVIOUS 5 years: no future data,
and the warming trend is removed, so the input doesn't encode the calendar year; the first version used a
fixed 2000-2025 mean and correlated 0.33 with the year, failing the trial gate) at the nearest ocean cell within 0.5 deg (~50 km);
inland rows stay blank. Research: one source until NASA MUR is added as the second.
"""
import glob
import os

import numpy as np
import pandas as pd

_D = {}
SST_DIR = "/home/cohedo/firescope_backfill/sst"


def _load():
    if "sst" in _D:
        return _D["sst"]
    import netCDF4
    frames, times = [], []
    for f in sorted(glob.glob(os.path.join(SST_DIR, "oisst_*.nc"))):
        with netCDF4.Dataset(f) as ds:
            frames.append(ds["sst"][:, 0, :, :].filled(np.nan))
            t = netCDF4.num2date(ds["time"][:], ds["time"].units, only_use_cftime_datetimes=False)
            times += [pd.Timestamp(str(x)[:10]) for x in t]
            lat, lon = ds["latitude"][:].filled(np.nan), ds["longitude"][:].filled(np.nan)
    sst = np.concatenate(frames)
    times = pd.DatetimeIndex(times)
    clim = np.stack([np.nanmean(sst[times.month == m], axis=0) for m in range(1, 13)])
    years = sorted(set(times.year))
    monthly = {(y, m): np.nanmean(sst[(times.year == y) & (times.month == m)], axis=0)
               for y in years for m in range(1, 13) if ((times.year == y) & (times.month == m)).any()}
    trailing = {}
    for y in years:
        for m in range(1, 13):
            prev = [monthly[(yy, m)] for yy in range(y - 5, y) if (yy, m) in monthly]
            if len(prev) >= 3:
                trailing[(y, m)] = np.nanmean(np.stack(prev), axis=0)
    _D["sst"] = (sst, times, lat, lon, clim, trailing)
    return _D["sst"]


def sst_anomaly(df, max_deg=0.5):
    sst, times, lat, lon, clim, trailing = _load()
    ocean = ~np.isnan(clim[0])
    oi, oj = np.where(ocean)
    olat, olon = lat[oi], lon[oj]
    tindex = {t: i for i, t in enumerate(times)}
    out = np.full(len(df), np.nan)
    la, lo = df["lat"].astype(float).values, df["lon"].astype(float).values
    d = pd.to_datetime(df["acq_date"].astype(str), errors="coerce")
    for k in range(len(df)):
        dist = np.hypot(olat - la[k], (olon - lo[k]) * np.cos(np.radians(la[k])))
        j = int(np.argmin(dist))
        if dist[j] > max_deg or pd.isna(d.iloc[k]):
            continue
        ti = tindex.get(d.iloc[k].normalize())
        if ti is None:
            continue
        base = trailing.get((d.iloc[k].year, d.iloc[k].month))
        if base is None:  # fewer than 3 earlier years (2000-2002): blank, never a made-up baseline
            continue
        v = sst[ti, oi[j], oj[j]] - base[oi[j], oj[j]]
        out[k] = v
    return out
