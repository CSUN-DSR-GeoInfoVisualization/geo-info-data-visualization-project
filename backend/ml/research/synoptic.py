"""Synoptic offshore pressure gradients (D8, 2026-11-29): the large-scale signal forecasters use for
Santa Ana and Diablo Red Flag days, which no FireScope input carried.

  Santa Ana: SLP(Tonopah, NV) - SLP(LAX)        Diablo: SLP(Winnemucca, NV) - SLP(SFO)
  hPa, positive = offshore push. Daily value = the peak hourly gradient in the Pacific day, using only
  hours where both ends have a value. Two independent sources (the >= 2-source rule):
    era5  - ECMWF/ERA5/HOURLY mean_sea_level_pressure at the four points (Earth Engine, ~5-day lag)
    asos  - measured station sea-level pressure, IEM ASOS (KTPH, KLAX, KWMC, KSFO; live, free, no key)

  python -m ml.research.synoptic --start 2001 --end 2025 --out synoptic_daily.csv
"""
import argparse
import csv
import datetime as dt
import io
import time

import numpy as np
import pandas as pd
import requests

POINTS = {"TPH": (38.06, -117.09), "LAX": (33.94, -118.41), "WMC": (40.90, -117.81), "SFO": (37.62, -122.37)}
PAIRS = {"santa_ana": ("TPH", "LAX"), "diablo": ("WMC", "SFO")}
ASOS = "https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py"
PACIFIC = "America/Los_Angeles"


def _daily_peak(hourly):
    """hourly: DataFrame indexed by Pacific timestamp, one column per station (hPa) -> daily peak per pair."""
    out = pd.DataFrame(index=sorted(set(hourly.index.date)))
    for name, (hi, lo) in PAIRS.items():
        g = (hourly[hi] - hourly[lo]).dropna()
        out[name] = g.groupby(g.index.date).max()
    out.index = [str(d) for d in out.index]
    return out


def era5_year(year):
    from ml.fire_danger import _ee
    ee = _ee()
    pts = ee.FeatureCollection([ee.Feature(ee.Geometry.Point(lo, la), {"k": k}) for k, (la, lo) in POINTS.items()])
    rows = []
    for m0 in range(1, 13, 3):  # quarters keep each request well under the element limit
        a = dt.date(year, m0, 1)
        b = dt.date(year + (m0 + 3 > 12), (m0 + 3 - 1) % 12 + 1, 1)
        c = ee.ImageCollection("ECMWF/ERA5/HOURLY").filterDate(str(a), str(b)).select("mean_sea_level_pressure")
        reg = c.getRegion(pts.geometry(), 30000).getInfo()
        hdr = reg[0]
        for r in reg[1:]:
            rows.append(dict(zip(hdr, r)))
    df = pd.DataFrame(rows)
    if df.empty:
        return pd.DataFrame()
    key = {round(la, 2): k for k, (la, lo) in POINTS.items()}
    df["st"] = df["latitude"].round(2).map(lambda v: min(key, key=lambda x: abs(x - v))).map(key)
    df["t"] = pd.to_datetime(df["time"], unit="ms", utc=True).dt.tz_convert(PACIFIC)  # already on the hour
    hourly = df.pivot_table(index="t", columns="st", values="mean_sea_level_pressure", aggfunc="mean") / 100.0
    return _daily_peak(hourly).add_suffix("_era5")


def asos_year(year):
    frames = {}
    for sid in POINTS:
        for attempt in range(4):
            try:
                r = requests.get(ASOS, params={"station": sid, "data": "mslp", "tz": PACIFIC, "format": "onlycomma",
                                               "missing": "empty", "report_type": [3, 4],
                                               "year1": year, "month1": 1, "day1": 1, "year2": year + 1, "month2": 1, "day2": 1},
                                 timeout=180, headers={"User-Agent": "FireScope/1.0"})
                r.raise_for_status()
                break
            except Exception:
                if attempt == 3:
                    raise
                time.sleep(30 * (attempt + 1))
        d = pd.DataFrame(list(csv.DictReader(io.StringIO(r.text))))
        if d.empty or "mslp" not in d:
            continue
        d["v"] = pd.to_numeric(d["mslp"], errors="coerce")
        d["t"] = pd.to_datetime(d["valid"]).dt.floor("h").dt.tz_localize(PACIFIC, ambiguous="NaT", nonexistent="NaT")
        frames[sid] = d.dropna(subset=["v", "t"]).groupby("t")["v"].mean()
    hourly = pd.DataFrame(frames)
    for sid in POINTS:
        if sid not in hourly:
            hourly[sid] = np.nan
    return _daily_peak(hourly).add_suffix("_asos")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", type=int, default=2001)
    ap.add_argument("--end", type=int, default=dt.date.today().year)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    parts = []
    for y in range(a.start, a.end + 1):
        e, s = era5_year(y), asos_year(y)
        parts.append(e.join(s, how="outer"))
        print(y, len(e), len(s), flush=True)
    # yearly chunks are cut in UTC, so a year-end Pacific date appears in two chunks with different
    # hours: the day's peak is the larger of the two partial peaks
    out = pd.concat(parts).groupby(level=0).max().sort_index()
    out.index.name = "date"
    out.to_csv(a.out)
    print(out.describe().round(2).to_string())


if __name__ == "__main__":
    main()
