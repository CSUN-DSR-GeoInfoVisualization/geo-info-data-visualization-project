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


# ---- live (v3.15): the same IEM endpoints and rules as the training backfill, so live values match training ----
IEM_SPC = "https://mesonet.agron.iastate.edu/cgi-bin/request/gis/spc_outlooks.py?d=1&type={kind}&sts={a}T00:00Z&ets={b}T00:00Z"
IEM_ASOS = ("https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py?{st}&data=wxcodes&year1={y1}&month1={m1}&day1={d1}"
            "&year2={y2}&month2={m2}&day2={d2}&tz=Etc/UTC&format=onlycomma&latlon=no&missing=empty&trace=empty"
            "&report_type=3&report_type=4")
STATIONS = __import__("os").path.join(__import__("os").path.dirname(__file__), "models", "thunder_stations.json")
UA = {"User-Agent": "FireScope (firescope.dev) live lightning risk"}


def _get(url, timeout):
    """GET with backoff on HTTP 429 / 5xx (IEM rate-limits bursts; 2026-12-02 parity run got 429)."""
    import time
    import requests
    for wait in (0, 30, 90, 240):
        time.sleep(wait)
        r = requests.get(url, headers=UA, timeout=timeout)
        if r.status_code not in (429, 500, 502, 503, 504):
            break
    r.raise_for_status()
    return r


def live_spc_polygons(date, kind="C", levels=None):
    """Day-1 categorical polygons for `date` from the latest product issued before 14:00 UTC (scripts_local/
    spc_backfill.py rule). Returns [(level, geometry)]; [] = an outlook with no thunder area; None = fetch failed."""
    import io, zipfile
    import requests
    import shapefile
    from shapely.geometry import shape
    d = dt.date.fromisoformat(str(date)[:10])
    levels = levels or LEVEL
    r = _get(IEM_SPC.format(kind=kind, a=d - dt.timedelta(days=1), b=d + dt.timedelta(days=2)), 120)
    if r.content.startswith(b"ERROR: no results"):  # no areas at all in the window
        return []
    z = zipfile.ZipFile(io.BytesIO(r.content))
    n = [x for x in z.namelist() if x.endswith(".shp")][0][:-4]
    sf = shapefile.Reader(shp=io.BytesIO(z.read(n + ".shp")), dbf=io.BytesIO(z.read(n + ".dbf")))
    names = [f[0] for f in sf.fields[1:]]
    cutoff, best = d.strftime("%Y%m%d") + "1400", None
    found = []
    for s_r in sf.iterShapeRecords():
        rec = dict(zip(names, s_r.record))
        exp = str(rec["EXPIRE"])
        if int(rec["DAY"]) != 1 or (kind == "C" and rec["CATEGORY"] != "CATEGORICAL") or (kind == "F" and rec["THRESHOLD"] not in ("ELEV", "CRIT", "EXTM", "IDRT", "SDRT")):
            continue
        if (dt.date(int(exp[:4]), int(exp[4:6]), int(exp[6:8])) - dt.timedelta(days=1)) != d or str(rec["PRODISS"]) > cutoff:
            continue
        found.append((str(rec["PRODISS"]), rec["THRESHOLD"], s_r.shape))
    if not found:
        return []  # parity with training (spc_backfill.py): a day with no qualifying area counts as no area (0)
    best = max(p for p, _, _ in found)
    return [(levels[t], shape(g.__geo_interface__)) for p, t, g in found if p == best and t in levels]


def live_prior_thunder(rows, date, days=3, km=50.0):
    """Share of thunder-capable stations within `km` reporting thunder on any of the `days` UTC days before `date`."""
    import io, json
    import requests
    st = json.load(open(STATIONS))["stations"]
    d = dt.date.fromisoformat(str(date)[:10]); a, b = d - dt.timedelta(days=days), d
    url = IEM_ASOS.format(st="&".join(f"station={s}" for s in st), y1=a.year, m1=a.month, d1=a.day, y2=b.year, m2=b.month, d2=b.day)
    r = _get(url, 300)
    t = pd.read_csv(io.StringIO(r.text))
    t["date"] = t["valid"].astype(str).str[:10]
    t["ts"] = t["wxcodes"].astype(str).str.contains("TS", na=False)
    g = t.groupby(["station", "date"]).agg(reports=("ts", "size"), thunder=("ts", "any")).reset_index()
    g = g[g["reports"] >= 12]
    lat, lon = rows["lat"].astype(float).values, rows["lon"].astype(float).values
    best = np.full(len(rows), np.nan)
    for _, day in g.groupby("date"):
        s = np.array([[st[x][0], st[x][1], float(v)] for x, v in zip(day["station"], day["thunder"]) if x in st])
        if not len(s):
            continue
        for i in range(len(rows)):
            dy = (s[:, 0] - lat[i]) * 111.0; dx = (s[:, 1] - lon[i]) * 111.0 * np.cos(np.radians(lat[i]))
            near = dx * dx + dy * dy <= km * km
            if near.any():
                v = s[near, 2].mean()
                best[i] = v if np.isnan(best[i]) else max(best[i], v)
    return best


def live_lightning_risk(rows, date, calib, dry=False):
    """lightning_risk for live rows: the v3.11c calibration (coef, intercept) applied to the two live sources.
    A source that fails is blank (unknown) and logged; both blank -> NaN, which the lightning part treats as unknown."""
    import logging
    log = logging.getLogger(__name__)
    lat, lon = rows["lat"].astype(float).values, rows["lon"].astype(float).values
    try:
        polys = live_spc_polygons(date)
        spc = np.full(len(rows), np.nan) if polys is None else np.zeros(len(rows))
        for lvl, g in polys or []:
            inside = contains_xy(g, lon, lat)
            spc[inside] = np.maximum(spc[inside], lvl)
        if polys is None:
            log.warning("lightning risk: no SPC Day-1 outlook issued before 14:00 UTC for %s (blank)", date)
    except Exception as e:
        spc = np.full(len(rows), np.nan); log.warning("lightning risk: SPC outlook fetch failed: %s", type(e).__name__)
    try:
        pt = live_prior_thunder(rows, date)
    except Exception as e:
        pt = np.full(len(rows), np.nan); log.warning("lightning risk: station thunder fetch failed: %s", type(e).__name__)
    if dry:  # v3.17: dry-thunder inputs (SPC fire-weather outlook + our own SPC thunder x dryness)
        try:
            fw = live_spc_polygons(date, kind="F", levels=DRY_LEVEL)
            dry_spc = np.full(len(rows), np.nan) if fw is None else np.zeros(len(rows))
            for lvl, g in fw or []:
                inside = contains_xy(g, lon, lat)
                dry_spc[inside] = np.maximum(dry_spc[inside], lvl)
        except Exception as e:
            dry_spc = np.full(len(rows), np.nan); log.warning("lightning risk: SPC fire-weather outlook fetch failed: %s", type(e).__name__)
        rows["spc_dry_thunder"] = dry_spc
        rows["own_dry_thunder"] = own_dry_thunder(spc, rows["rh_min_event"]) if "rh_min_event" in rows else np.nan
    w, b0 = np.asarray(calib["coef"][0], float), float(calib["intercept"][0])
    X = np.c_[np.nan_to_num(spc), ~np.isnan(spc), np.nan_to_num(pt), ~np.isnan(pt)]
    out = 1 / (1 + np.exp(-(b0 + X @ w)))
    out[np.isnan(spc) & np.isnan(pt)] = np.nan
    return out, {"spc_known": float(np.mean(~np.isnan(spc))), "station_known": float(np.mean(~np.isnan(pt)))}


# ---- F5 (2026-12-02): dry thunderstorms, Red Flag's own lightning criterion ----
SPC_FW = "/home/cohedo/firescope_backfill/spc_fw_daily"
DRY_LEVEL = {"IDRT": 1, "SDRT": 2}
_F: dict = {}


def spc_dry_thunder(rows):
    """SPC Day-1 FIRE WEATHER outlook dry-thunderstorm level at the point (0 none, 1 isolated, 2 scattered), from the
    latest product issued before 14:00 UTC (scripts_local/spc_fw_backfill.py). The categories exist only from 2014:
    earlier rows are NaN (lesson 19), never 0."""
    if "d" not in _F:
        t = pd.concat([pd.read_csv(f) for f in glob.glob(f"{SPC_FW}/*.csv")], ignore_index=True)
        t = t[t["threshold"].isin(DRY_LEVEL.keys())]
        _F["d"] = {d: [(DRY_LEVEL[r.threshold], wkt.loads(r.wkt)) for r in g.itertuples()] for d, g in t.groupby("date")}
    lat, lon = rows["lat"].astype(float).values, rows["lon"].astype(float).values
    day = rows["acq_date"].astype(str).str[:10].values
    out = np.where(day >= "2014-01-01", 0.0, np.nan)
    for d in np.unique(day[day >= "2014-01-01"]):
        idx = np.flatnonzero(day == d)
        for lvl, g in _F["d"].get(d, []):
            inside = contains_xy(g, lon[idx], lat[idx])
            out[idx[inside]] = np.maximum(out[idx[inside]], lvl)
    return out


def own_dry_thunder(spc_category, rh_min):
    """Second, independent dry-thunder signal: the SPC thunderstorm-outlook level times how dry the day's minimum
    humidity is (full at <= 10 %, zero at >= 40 %)."""
    rh = pd.to_numeric(pd.Series(rh_min), errors="coerce").values
    return np.asarray(spc_category, float) * np.clip((40.0 - rh) / 30.0, 0.0, 1.0)
