"""Daily training-data ingest for continuous retraining.

POST /api/internal/ml/ingest  (X-Internal-Token, hit by the daily GitHub Action)

Pulls the last N days of FIRMS VIIRS fire detections over California, samples a
matched set of no-fire points, computes the 6 model features for each via the
same live modules production already uses, and RETURNS them as JSON rows.

It does NOT persist anything: feature computation happens here (on Render, where
the live modules + their caches live), but the rows are stored in the GitHub
repo by the calling workflow (CSV append + commit). That keeps the growing
training set in free storage with zero database cost-risk.
"""
import os
import re
import json
import time
import csv
import random
import logging
import threading
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout

import requests
from datetime import datetime, timedelta
from flask import Blueprint, request, jsonify

from data.features import get_feature
from data.live_weather import get_weather_daily
from ml.geo_checks import on_ca_land, _county_features

logger = logging.getLogger(__name__)
ml_ingest_bp = Blueprint("ml_ingest", __name__)


def html_escape(s) -> str:
    if s is None:
        return ""
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))

FIRMS_MAP_KEY = os.getenv("FIRMS_MAP_KEY", "")
FIRMS_BASE = "https://firms.modaps.eosdis.nasa.gov/api/area/csv"
CA_BBOX = (-124.0, 32.0, -114.0, 42.0)  # lon_min, lat_min, lon_max, lat_max

# Per-run caps: bound endpoint runtime. Each point = several external feature
# fetches (~0.5-1s when cold), and the gunicorn worker timeout is 90s, so we keep
# the point count low AND enforce a hard wall-clock budget below. The dataset
# grows across daily runs, so a modest per-run count is fine.
MAX_FIRE_PER_RUN = 15
# Point-loop budget. Lowered from 55 because each run now also does pre-loop work
# (active-perimeter load + a wider FIRMS avoidance fetch) and a per-point
# cross-source weather call; keeping the loop at 35s leaves comfortable headroom
# under the gunicorn worker timeout. The dataset grows across daily runs, so a
# smaller per-run yield is fine.
TIME_BUDGET_SECONDS = 60
# Each class gets its OWN slice of the budget. Previously both shared one
# deadline with fires processed first, so a busy fire day left nothing for the
# negatives — they hit zero on 12 of 14 ingest days. Since every row is built
# from historical data (fires 6 days back, controls a year before that), both
# classes cost the same per point, so the split is even.
FIRE_BUDGET_SECONDS = 30
CONTROL_BUDGET_SECONDS = 30

# Column order the workflow appends to california_daily.csv (must match the base
# CSV header: the 6 features + label, plus provenance).
ROW_COLS = ["lat", "lon", "acq_date", "evi", "air_temp_encoded", "wind",
            "humidity", "elevation", "kbdi", "fire", "source"]

# Data-quality gate. Physical bounds for each model feature — a computed row that
# falls outside any of these is DROPPED before it can reach the training set, so a
# corrupted or degenerate upstream fetch (e.g. a failed API returning 0/NaN, or an
# out-of-CA point) never poisons the model. Bounds are deliberately wide: real CA
# extremes plus margin.
#   air_temp_encoded = (°C + 273.15) / 0.02 → ~-40°C..60°C maps to 11657..16657
FEATURE_BOUNDS = {
    "evi":              (-0.2, 1.0),
    "air_temp_encoded": (10000.0, 18000.0),
    "wind":             (0.0, 120.0),
    "humidity":         (0.0, 100.0),
    "elevation":        (-100.0, 5000.0),
    "kbdi":             (0.0, 800.0),
}


def _row_quality_issue(row, bbox=None):
    """Return a human-readable reason string if the row fails the data-quality
    gate, or None if the row is clean and safe to append to the training set.
    bbox (lon0, lat0, lon1, lat1): the region rows may come from; default California (West pilot 2026-12-04 passes its states')."""
    import math
    lat, lon = row.get("lat"), row.get("lon")
    lon0, lat0, lon1, lat1 = bbox or CA_BBOX
    if lat is None or lon is None or not (lat0 <= lat <= lat1 and lon0 <= lon <= lon1):
        return f"coords {lat},{lon} outside {'CA' if bbox is None else 'the region'} bbox"
    for key, (lo, hi) in FEATURE_BOUNDS.items():
        v = row.get(key)
        if v is None or (isinstance(v, float) and math.isnan(v)):
            return f"{key} missing/NaN"
        if not (lo <= v <= hi):
            return f"{key}={v} outside [{lo}, {hi}]"
    return None


def _features_for(lat, lon):
    """Today's features for a point, using the DAILY-AGGREGATE weather definition
    the model is trained on (see data.live_weather.get_weather_daily).

    Weather is fetched once and every field is read from that one response. An
    ingest row must be all-or-nothing: mixing a live reading for one feature with
    a defaulted or IDW-estimated value for another produces a row that looks clean
    to the range gate but isn't a real observation. If the fetch fails the caller
    drops the point rather than inventing a row."""
    from data.live_evi_gee import get_evi_live
    from data.live_elevation import get_elevation
    from data.live_kbdi_cached import get_kbdi_cached
    wx = get_weather_daily(lat, lon)
    return {
        "evi": float(get_evi_live(lat, lon)),
        "air_temp_encoded": (float(wx["temperature_celsius"]) + 273.15) / 0.02,
        "wind": float(wx["wind_speed"]),
        "humidity": float(wx["humidity"]),
        "elevation": float(get_elevation(lat, lon)),
        "kbdi": float(get_kbdi_cached(lat, lon)),
    }




def _weather_for_date(lat, lon, date_str):
    """Daily-archive weather for a specific past date (±3-day mean), matching the
    base training set's feature definition (wind_speed_10m_max, temp/humidity
    daily mean). Returns {wind, air_temp_encoded, humidity} or None if the archive
    has no data yet (recent dates lag a few days). Used by the backtest so recent
    fires are scored with weather AT fire time, not current weather."""
    import datetime as _dt
    try:
        t = _dt.datetime.strptime(date_str, "%Y-%m-%d")
    except (ValueError, TypeError):
        return None
    start = (t - _dt.timedelta(days=3)).strftime("%Y-%m-%d")
    # The archive rejects any end_date after today, which failed the whole lookup
    # for the last 3 days of dates; clamp to the newest day it holds.
    end = min(t + _dt.timedelta(days=3), _dt.datetime.utcnow() - _dt.timedelta(days=1)).strftime("%Y-%m-%d")
    from data.open_meteo import archive, RateLimited
    for attempt in range(3):
        try:
            r = archive({
                "latitude": lat, "longitude": lon, "start_date": start, "end_date": end,
                "daily": "wind_speed_10m_max,temperature_2m_mean,relative_humidity_2m_mean",
                "wind_speed_unit": "ms", "timezone": "America/Los_Angeles",
            })
            break
        except RateLimited:
            raise  # never silently drop to fewer weather sources
        except Exception as e:
            if attempt == 2:
                logger.warning("archive weather failed @ %.3f,%.3f %s: %s", lat, lon, date_str, e)
                return None
            time.sleep(3 * (attempt + 1))
    try:
        d = r.json().get("daily", {})
        winds = [v for v in d.get("wind_speed_10m_max", []) if v is not None]
        temps = [v for v in d.get("temperature_2m_mean", []) if v is not None]
        hums = [v for v in d.get("relative_humidity_2m_mean", []) if v is not None]
        if not winds or not temps or not hums:
            return None
        import statistics
        return {
            "wind": float(statistics.mean(winds)),
            "air_temp_encoded": (float(statistics.mean(temps)) + 273.15) / 0.02,
            "humidity": float(statistics.mean(hums)),
        }
    except Exception:
        return None


_POWER_URL = "https://power.larc.nasa.gov/api/temporal/daily/point"


def _power_weather_for_date(lat, lon, date_str):
    """NASA POWER (MERRA-2) weather over the same ±3-day window and with the same
    definitions as _weather_for_date (ERA5): mean temperature, mean RH, mean of the
    daily 10 m wind max. An independent reanalysis, so it serves both as the backup
    when Open-Meteo fails and as the cross-reference when both answer. Returns the
    get_weather key names, or None (POWER lags ~3 days and fills gaps with -999)."""
    import datetime as _dt
    import statistics
    from data import nasa_power
    from data.open_meteo import RateLimited
    t = _dt.datetime.strptime(date_str, "%Y-%m-%d")
    lo, hi = (t - _dt.timedelta(days=3)).strftime("%Y%m%d"), (t + _dt.timedelta(days=3)).strftime("%Y%m%d")
    for attempt in range(3):
        try:
            p = nasa_power.window(lat, lon, date_str)
            vals = {k: [v for d, v in p[k].items() if lo <= d <= hi and v != -999.0]
                    for k in ("T2M", "RH2M", "WS10M_MAX")}
            if not all(vals.values()):
                return None
            return {"temperature_celsius": statistics.mean(vals["T2M"]),
                    "humidity": statistics.mean(vals["RH2M"]),
                    "wind_speed": statistics.mean(vals["WS10M_MAX"])}
        except RateLimited:
            raise  # never silently drop a weather source
        except Exception as e:
            if attempt == 2:
                logger.warning("POWER weather failed @ %.3f,%.3f %s: %s", lat, lon, date_str, e)
                return None
            time.sleep(3 * (attempt + 1))


def _rtma_weather_for_date(lat, lon, date_str):
    """NOAA RTMA (2.5 km hourly analysis of surface observations, the NWS
    'analysis of record') via Earth Engine, over the same ±3-day Pacific-time
    window and definitions as _weather_for_date. Get_weather key names, or None."""
    import datetime as _dt
    import math
    import statistics
    from collections import defaultdict
    from zoneinfo import ZoneInfo
    from data.live_evi_gee import _ensure_ee_initialized
    try:
        _ensure_ee_initialized()
        import ee
        t = _dt.datetime.strptime(date_str, "%Y-%m-%d")
        rows = (ee.ImageCollection("NOAA/NWS/RTMA")
                .filterDate((t - _dt.timedelta(days=3)).strftime("%Y-%m-%dT07:00:00"),
                            (t + _dt.timedelta(days=4)).strftime("%Y-%m-%dT09:00:00"))
                .select(["TMP", "DPT", "WIND"])
                .getRegion(ee.Geometry.Point(lon, lat), 2500).getInfo())
    except Exception as e:
        logger.warning("RTMA weather failed @ %.3f,%.3f %s: %s", lat, lon, date_str, e)
        return None
    hdr, la = rows[0], ZoneInfo("America/Los_Angeles")
    it, idp, iw, ims = hdr.index("TMP"), hdr.index("DPT"), hdr.index("WIND"), hdr.index("time")
    lo, hi = (t - _dt.timedelta(days=3)).date(), (t + _dt.timedelta(days=3)).date()
    days = defaultdict(lambda: ([], [], []))
    for r in rows[1:]:
        if None in (r[it], r[idp], r[iw]):
            continue
        day = _dt.datetime.fromtimestamp(r[ims] / 1000, _dt.timezone.utc).astimezone(la).date()
        if lo <= day <= hi:
            tc, td = r[it], r[idp]
            days[day][0].append(tc)
            days[day][1].append(100 * math.exp(17.625 * td / (243.04 + td)) / math.exp(17.625 * tc / (243.04 + tc)))
            days[day][2].append(r[iw])
    good = [v for v in days.values() if len(v[0]) >= 18]
    if len(good) < 5:
        return None
    return {"temperature_celsius": statistics.mean(statistics.mean(v[0]) for v in good),
            "humidity": statistics.mean(statistics.mean(v[1]) for v in good),
            "wind_speed": statistics.mean(max(v[2]) for v in good)}


class CrossSourceMismatch(Exception):
    """Two weather sources disagree grossly and there is no third to break the tie."""


# Per-feature weights, learned 2026-11-25 like the NWS National Blend: inverse
# squared mean absolute error against 212 station samples (15 ASOS airports, 7
# independent USCRN sites, Jun-Nov 2026), checked leaving whole sites out.
# Humidity: the blend beats any single source (4.47 vs RTMA 4.82, ERA5 6.20 RH
# pts). Temperature and wind: RTMA alone beats every blend (0.59 vs 0.65 C;
# 1.98 vs 2.45 m/s), so the others are fallbacks only.
WEATHER_WEIGHTS = {
    "humidity": {"rtma": 0.55, "era5": 0.33, "merra2": 0.11},
    "temperature_celsius": {"rtma": 1.0},
    "wind_speed": {"rtma": 1.0},
}
WEATHER_FALLBACK = ("rtma", "era5", "merra2")
# Gross-error tolerances, above the largest disagreement seen between sources
# that each matched their station.
WEATHER_TOL = {"temperature_celsius": 8.0, "humidity": 30.0, "wind_speed": 5.0}


def _blend_weather(sources):
    """sources: {name: {temperature_celsius, humidity, wind_speed}} for each
    source that answered. With 3+ sources, one grossly off the median is dropped
    for that feature; with 2 that disagree there is no tiebreak, so the point is
    rejected. Returns (blended, notes)."""
    import statistics
    out, notes = {}, []
    for k, tol in WEATHER_TOL.items():
        vals = {s: v[k] for s, v in sources.items()}
        if len(vals) >= 3:
            med = statistics.median(vals.values())
            for name in [n for n, x in vals.items() if abs(x - med) > tol]:
                notes.append(f"{name} {k} outlier ({vals.pop(name):.1f} vs median {med:.1f})")
        elif len(vals) == 2 and abs(max(vals.values()) - min(vals.values())) > tol:
            raise CrossSourceMismatch(f"{k} disagree: " + ", ".join(f"{n}={x:.1f}" for n, x in vals.items())
                                      + f" (>{tol}, no third source)")
        w = {n: WEATHER_WEIGHTS[k].get(n, 0.0) for n in vals}
        if sum(w.values()) > 0:
            out[k] = sum(w[n] * vals[n] for n in vals) / sum(w.values())
        else:
            out[k] = vals[next(n for n in WEATHER_FALLBACK if n in vals)]
    return out, notes


def _features_for_date(lat, lon, date_str):
    """Like _features_for but with weather AT the given date (archive). Falls back
    to current weather if the archive has no data for that date yet.

    EVI and KBDI are the CURRENT values, which is acceptable only because the one
    caller (the backtest) scores fires from the last few days, where "current" and
    "at the fire" are the same composite and the same drought window. For dates
    further back use _features_for_historical."""
    wx = _weather_for_date(lat, lon, date_str)
    if wx is None:
        return _features_for(lat, lon)
    return {
        "evi": float(get_feature(lat, lon, "evi")),
        "air_temp_encoded": wx["air_temp_encoded"],
        "wind": wx["wind"],
        "humidity": wx["humidity"],
        "elevation": float(get_feature(lat, lon, "elevation")),
        "kbdi": float(get_feature(lat, lon, "kbdi")),
    }


def _prior_year(date_str):
    """Same calendar date, one year earlier — the matched control's date."""
    import datetime as _dt
    t = _dt.datetime.strptime(date_str, "%Y-%m-%d")
    try:
        return t.replace(year=t.year - 1).strftime("%Y-%m-%d")
    except ValueError:                      # 29 February
        return t.replace(year=t.year - 1, day=28).strftime("%Y-%m-%d")


# Raw per-source weather kept beside the blend, so a new source or new skill weights
# can be applied to existing rows without re-fetching or replacing them.
WEATHER_SOURCES = ("rtma", "era5", "merra2")
RAW_WEATHER_COLS = [f"{s}_{k}" for s in WEATHER_SOURCES for k in ("temperature_celsius", "humidity", "wind_speed")]


# Tag on every Weather App Plan row: how its weather was made. The trainer refuses
# rows without it. Bump when WEATHER_WEIGHTS is replaced by a calibration file.
WEATHER_METHOD = "skill_weighted_v0"
WEATHERAPP_COLS = (ROW_COLS + ["sensor", "pixel_m", "n_weather_sources", "weather_method", "control_type",
                               "fire_acres", "fire_start", "fire_id"] + RAW_WEATHER_COLS)


def _weather_sources(lat, lon, date_str):
    """Each weather source's own reading on date_str, {name: {k: value}}; a source
    with no answer is absent. RateLimited propagates."""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=3) as ex:
        f_era5 = ex.submit(_weather_for_date, lat, lon, date_str)          # Open-Meteo archive (ERA5)
        f_merra2 = ex.submit(_power_weather_for_date, lat, lon, date_str)  # NASA POWER (MERRA-2)
        f_rtma = ex.submit(_rtma_weather_for_date, lat, lon, date_str)     # NOAA RTMA (stations)
        era5 = f_era5.result()
        sources = {"rtma": f_rtma.result(), "merra2": f_merra2.result(),
                   "era5": era5 and {"temperature_celsius": era5["air_temp_encoded"] * 0.02 - 273.15,
                                     "humidity": era5["humidity"], "wind_speed": era5["wind"]}}
    return {n: v for n, v in sources.items() if v}


# Event-day fire-weather inputs (Weather App Plan, Model B). Window = the fire day
# and the day before (Pacific); rain = the 7 days to the fire day. Stored as raw
# per-source readings and blended at training time by measured skill.
EVENT_KEYS = ("gust_event", "offshore_event", "rh_min_event", "vpd_max_event", "rain_7d")
RAW_EVENT_COLS = [f"{s}_{k}" for s in WEATHER_SOURCES for k in EVENT_KEYS]
from ml.fire_danger import DANGER_COLS, NORMAL_COLS, SOIL_COLS  # noqa: E402  (fire-danger raw columns)
WEATHERAPP_COLS = WEATHERAPP_COLS + RAW_EVENT_COLS + DANGER_COLS + NORMAL_COLS + SOIL_COLS
RTMA_GUST_FROM = "2014-02-01"  # RTMA GUST band is empty before this (verified in Earth Engine 2026-11-26)
OFFSHORE_FROM_DEG = 45.0       # wind FROM the north-east: Santa Ana / Diablo direction


def _es(t):  # saturation vapour pressure, kPa (Tetens)
    import math
    return 0.6108 * math.exp(17.27 * t / (t + 237.3))


def _offshore(speed, from_deg):
    import math
    return speed * math.cos(math.radians(from_deg - OFFSHORE_FROM_DEG))


def _era5_event(lat, lon, date_str):
    import datetime as _dt
    from data.open_meteo import archive
    t = _dt.date.fromisoformat(date_str)
    x = archive({"latitude": lat, "longitude": lon, "start_date": str(t - _dt.timedelta(days=6)), "end_date": str(t),
                 "daily": "wind_gusts_10m_max,wind_speed_10m_max,wind_direction_10m_dominant,"
                          "relative_humidity_2m_min,vapour_pressure_deficit_max,precipitation_sum",
                 "wind_speed_unit": "ms", "timezone": "America/Los_Angeles"}, timeout=60).json()["daily"]
    ev = lambda k: [v for v in x[k][-2:] if v is not None]
    off = [_offshore(s_, d_) for s_, d_ in zip(x["wind_speed_10m_max"][-2:], x["wind_direction_10m_dominant"][-2:])
           if s_ is not None and d_ is not None]
    rain = [v for v in x["precipitation_sum"] if v is not None]
    out = {"gust_event": max(ev("wind_gusts_10m_max"), default=None), "offshore_event": max(off, default=None),
           "rh_min_event": min(ev("relative_humidity_2m_min"), default=None),
           "vpd_max_event": max(ev("vapour_pressure_deficit_max"), default=None),
           "rain_7d": sum(rain) if len(rain) == 7 else None}
    return {k: v for k, v in out.items() if v is not None}


def _power_event(lat, lon, date_str):
    """MERRA-2 via POWER, same request as the weather window. No gust. Min RH and
    max VPD from the day's max temperature and its vapour pressure (QV2M, PS)."""
    import datetime as _dt
    from data import nasa_power
    p = nasa_power.window(lat, lon, date_str)
    t = _dt.date.fromisoformat(date_str)
    days = [(t - _dt.timedelta(days=i)).strftime("%Y%m%d") for i in (1, 0)]
    week = [(t - _dt.timedelta(days=i)).strftime("%Y%m%d") for i in range(7)]
    ok = lambda k, d: k in p and p[k].get(d, -999.0) != -999.0
    rh, vpd, off = [], [], []
    for d in days:
        if all(ok(k, d) for k in ("QV2M", "PS", "T2M_MAX")):
            q = p["QV2M"][d] / 1000.0
            e = q * p["PS"][d] / (0.622 + 0.378 * q)
            es = _es(p["T2M_MAX"][d])
            rh.append(min(100.0, 100.0 * e / es)); vpd.append(max(0.0, es - e))
        if ok("WS10M_MAX", d) and ok("WD10M", d):
            off.append(_offshore(p["WS10M_MAX"][d], p["WD10M"][d]))
    out = {"offshore_event": max(off, default=None), "rh_min_event": min(rh, default=None),
           "vpd_max_event": max(vpd, default=None),
           "rain_7d": sum(p["PRECTOTCORR"][d] for d in week) if all(ok("PRECTOTCORR", d) for d in week) else None}
    return {k: v for k, v in out.items() if v is not None}


def _rtma_event(lat, lon, date_str):
    """Hourly RTMA over the two event days (Pacific). No rain (RTMA's precip is not
    a gauge analysis). Gust only from RTMA_GUST_FROM."""
    import datetime as _dt
    from zoneinfo import ZoneInfo
    from data.live_evi_gee import _ensure_ee_initialized
    _ensure_ee_initialized()
    import ee
    t = _dt.date.fromisoformat(date_str)
    rows = (ee.ImageCollection("NOAA/NWS/RTMA")
            .filterDate(f"{t - _dt.timedelta(days=1)}T07:00:00", f"{t + _dt.timedelta(days=1)}T09:00:00")
            .select(["TMP", "DPT", "WIND", "WDIR", "GUST"])
            .getRegion(ee.Geometry.Point(lon, lat), 2500).getInfo())
    h, la = rows[0], ZoneInfo("America/Los_Angeles")
    want = {str(t - _dt.timedelta(days=1)), str(t)}
    rh, vpd, off, gust, hours = [], [], [], [], 0
    for r in rows[1:]:
        if str(_dt.datetime.fromtimestamp(r[h.index("time")] / 1000, _dt.timezone.utc).astimezone(la).date()) not in want:
            continue
        tc, td, w, wd, g = (r[h.index(b)] for b in ("TMP", "DPT", "WIND", "WDIR", "GUST"))
        if tc is not None and td is not None:
            hours += 1
            rh.append(min(100.0, 100.0 * _es(td) / _es(tc))); vpd.append(max(0.0, _es(tc) - _es(td)))
        if w is not None and wd is not None:
            off.append(_offshore(w, wd))
        if g is not None and date_str >= RTMA_GUST_FROM:
            gust.append(g)
    if hours < 36:  # most of the 48 hours, or the min/max is not the day's
        return {}
    out = {"gust_event": max(gust) if len(gust) >= 36 else None, "offshore_event": max(off, default=None),
           "rh_min_event": min(rh), "vpd_max_event": max(vpd)}
    return {k: v for k, v in out.items() if v is not None}


def _event_sources(lat, lon, date_str):
    """{source: {event key: value}}; a source that fails is absent (logged), except
    RateLimited, which propagates like the weather sources."""
    from concurrent.futures import ThreadPoolExecutor
    from data.open_meteo import RateLimited
    fns = {"era5": _era5_event, "merra2": _power_event, "rtma": _rtma_event}
    out = {}
    with ThreadPoolExecutor(max_workers=3) as ex:
        futs = {n: ex.submit(f, lat, lon, date_str) for n, f in fns.items()}
        for n, f in futs.items():
            try:
                v = f.result()
            except RateLimited:
                raise
            except Exception as e:
                logger.warning("%s event weather failed @ %.3f,%.3f %s: %s", n, lat, lon, date_str, e)
                continue
            if v:
                out[n] = v
    return out


# A timed-out thread can still be in the provider SDK. Keep at most two
# outstanding calls per provider per process, even across overlapping requests.
_EVI_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="ingest-evi")
_EVI_SLOTS = {name: threading.BoundedSemaphore(2) for name in ("Earth Engine", "ORNL")}
_EVI_WAIT = 5.0


_CATALOG_SLOT = threading.Lock()


# NASA ended Terra science on 2026-12-01: its last composite (2026-11-17) covers fires to 12-19.
TERRA_LAST_FIRE_DAY = "2026-12-19"


def evi_product_for(fire_day):
    """MODIS product for a fire row AND its controls. One satellite per pair: Terra on one side and Aqua on the
    other would write the sensor difference into the label."""
    return "MYD13Q1" if fire_day > TERRA_LAST_FIRE_DAY else "MOD13Q1"


def _aqua_catalog():
    """Newest Aqua start day across Earth Engine and NASA's California granules."""
    from ml.fire_danger import _ee
    ee = _ee()
    image = ee.ImageCollection("MODIS/061/MYD13Q1").sort("system:time_start", False).first()
    gee = image.date().format("YYYY-MM-dd").getInfo()
    response = requests.get("https://cmr.earthdata.nasa.gov/search/granules.json", params={
        "short_name": "MYD13Q1", "version": "061", "bounding_box": ",".join(map(str, CA_BBOX)),
        "page_size": 1, "sort_key": "-start_date",
    }, timeout=3)
    response.raise_for_status()
    nasa = response.json()["feed"]["entry"][0]["time_start"][:10]
    return max(datetime.strptime(day, "%Y-%m-%d") for day in (gee, nasa)).date().isoformat()


def _latest_aqua():
    # Unknown availability must leave the normal pixel and fallback path open.
    # The SDK may continue after a timeout, so allow only one outstanding probe.
    if not _CATALOG_SLOT.acquire(blocking=False):
        return None
    try:
        task = _EVI_POOL.submit(_aqua_catalog)
    except Exception:
        _CATALOG_SLOT.release()
        return None
    task.add_done_callback(lambda _: _CATALOG_SLOT.release())
    try:
        return task.result(timeout=_EVI_WAIT)
    except Exception as exc:
        logger.info("Aqua catalog unavailable (%s), using pixel checks", type(exc).__name__)
        return None


class VegetationUnavailable(RuntimeError):
    """Provider categories safe for the ingest alert."""


def _ingest_evi(lat, lon, day, deadline, product="MOD13Q1"):
    from data.live_evi_gee import get_evi_at
    from data.live_evi import get_evi_at_ornl

    failures = []
    for name, fn, kwargs in (("Earth Engine", get_evi_at, {}), ("ORNL", get_evi_at_ornl, {"quick": True})):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            failures.append("class budget exhausted")
            break
        slot = _EVI_SLOTS[name]
        if not slot.acquire(blocking=False):
            failures.append(f"{name} busy")
            continue
        try:
            task = _EVI_POOL.submit(fn, lat, lon, day, product=product, **kwargs)
        except Exception:
            slot.release()
            raise
        task.add_done_callback(lambda _, lock=slot: lock.release())
        try:
            return task.result(timeout=min(_EVI_WAIT, remaining))
        except (FutureTimeout, requests.Timeout):
            reason = "timeout"
        except Exception as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            reason = f"HTTP {status}" if status else type(exc).__name__
            if str(exc).startswith(("GEE returned no EVI", "no valid ORNL EVI")):
                reason = "no valid pixel"
        failures.append(f"{name} {reason}")
    raise VegetationUnavailable("Historical EVI unavailable: " + ", ".join(failures))


def _features_for_historical(lat, lon, date_str, raw=None, elevation=None, *, deadline=None, evi_product="MOD13Q1"):
    """EVERY time-varying feature as it was on `date_str` — weather, vegetation
    and drought. Used to build matched control rows a year back, where reusing
    today's EVI or KBDI would pair last year's wind with this year's drought and
    manufacture a row that never existed.

    Every feature has a backup source measuring the same quantity, and the row is
    never filled with an interpolated value: if a feature has no source left, this
    raises and the caller drops the point. Weather comes from RTMA, ERA5 and
    MERRA-2 fetched in parallel and combined by _blend_weather (which raises
    CrossSourceMismatch). `evi_product` is the pair's satellite (evi_product_for(fire day)).
    Returns (features, number of weather sources used)."""
    from data.live_evi_gee import get_evi_at
    from data.live_evi import get_evi_at_ornl
    from data.live_elevation import get_elevation
    from data.live_kbdi import get_kbdi_at
    from ml.fire_danger import danger_sources
    # Check vegetation first so a missing pixel does not consume weather calls.
    if deadline is not None:
        evi = _ingest_evi(lat, lon, date_str, deadline, evi_product)
        if time.monotonic() >= deadline:
            raise VegetationUnavailable("Ingest budget exhausted during historical EVI lookup")
    with ThreadPoolExecutor(max_workers=3) as ex:  # event + fire-danger readings in parallel: no added latency
        f_ev = ex.submit(_event_sources, lat, lon, date_str) if raw is not None else None
        f_fd = ex.submit(danger_sources, lat, lon, date_str) if raw is not None else None
        sources = _weather_sources(lat, lon, date_str)
        events = f_ev.result() if f_ev else {}
        danger = f_fd.result() if f_fd else {}
    if raw is not None:  # caller wants each source's own reading (missing source = absent)
        raw.update({f"{n}_{k}": x for n, v in sources.items() for k, x in v.items()})
        raw.update({f"{n}_{k}": x for n, v in events.items() for k, x in v.items()})
        raw.update(danger)
    if len(sources) < 2:  # one source has nothing to cross-check it against
        raise RuntimeError(f"only {len(sources)} weather source(s) ({', '.join(sources) or 'none'}) on {date_str}; need 2")
    wx, notes = _blend_weather(sources)
    if notes:
        logger.warning("weather outlier dropped @ %.3f,%.3f %s: %s", lat, lon, date_str, "; ".join(notes))
    if deadline is None:
        try:
            evi = get_evi_at(lat, lon, date_str, product=evi_product)  # Earth Engine
        except Exception as e:
            logger.warning("GEE EVI failed @ %.3f,%.3f, using ORNL: %s", lat, lon, e)
            evi = get_evi_at_ornl(lat, lon, date_str, product=evi_product)  # ORNL DAAC, same product
    return {
        "evi": float(evi),
        "air_temp_encoded": (wx["temperature_celsius"] + 273.15) / 0.02,
        "wind": wx["wind_speed"],
        "humidity": wx["humidity"],
        "elevation": float(elevation if elevation is not None else get_elevation(lat, lon)),
        "kbdi": float(get_kbdi_at(lat, lon, date_str)),
    }, len(sources)


INGEST_LAG_DAYS = 6



# Label-quality gate (Layer 2a): drop low-confidence FIRMS detections. VIIRS
# reports confidence as 'l'/'n'/'h' (low/nominal/high); low-confidence pixels are
# the usual false positives (industrial heat, flares, sun glint), so labelling
# them fire=1 is label noise. We keep nominal + high only.
_LOW_CONFIDENCE = {"l", "low"}


def _is_low_confidence(val: str) -> bool:
    v = (val or "").strip().lower()
    if v in _LOW_CONFIDENCE:
        return True
    # MODIS-style numeric confidence (0-100): treat <30 as low.
    try:
        return float(v) < 30.0
    except (ValueError, TypeError):
        return False


def _fetch_firms(days, date=""):
    """Returns (kept_detections, n_low_confidence_dropped). kept = list of
    (lat, lon, acq_date) for nominal/high-confidence fire pixels only."""
    if days > 5:  # FIRMS's area API takes 1-5 days per request (rejects more since Nov 2026)
        import datetime as _d
        start = _d.date.fromisoformat(date) if date else _d.datetime.utcnow().date() - _d.timedelta(days=days - 1)
        fires, low = [], 0
        for k in range(0, days, 5):
            f, l = _fetch_firms(min(5, days - k), str(start + _d.timedelta(days=k)))
            fires += f
            low += l
        return fires, low
    if not FIRMS_MAP_KEY:
        return [], 0
    lon0, lat0, lon1, lat1 = CA_BBOX
    # NOAA-20, not S-NPP: SNPP NRT went empty ~2026-11-06 and silently zeroed the ingest.
    url = f"{FIRMS_BASE}/{FIRMS_MAP_KEY}/VIIRS_NOAA20_NRT/{lon0},{lat0},{lon1},{lat1}/{days}" + (f"/{date}" if date else "")
    r = requests.get(url, timeout=30)
    r.raise_for_status()
    lines = r.text.strip().split("\n")
    if len(lines) < 2:
        return [], 0
    h = lines[0].split(",")
    try:
        li, oi, di = h.index("latitude"), h.index("longitude"), h.index("acq_date")
    except ValueError:
        return [], 0
    ci = h.index("confidence") if "confidence" in h else -1
    out, low = [], 0
    for line in lines[1:]:
        c = line.split(",")
        try:
            if ci >= 0 and _is_low_confidence(c[ci]):
                low += 1
                continue
            out.append((float(c[li]), float(c[oi]), c[di]))
        except (ValueError, IndexError):
            continue
    return out, low



_STATIC_SOURCES = None


def _is_static_source(lat, lon):
    """True near a known static heat source (refinery, plant, flare): a 0.01 deg
    cell, or its neighbour, with FIRMS archive type-2 detections. Built by
    `ml.backfill_matched static-mask`; the NRT feed has no type field."""
    global _STATIC_SOURCES
    if _STATIC_SOURCES is None:
        path = os.path.join(os.path.dirname(__file__), "..", "ml", "training_data", "static_heat_sources.csv")
        try:
            with open(path, newline="") as f:
                _STATIC_SOURCES = {(round(float(r["lat"]), 2), round(float(r["lon"]), 2)) for r in csv.DictReader(f)}
        except FileNotFoundError:
            logger.warning("static_heat_sources.csv missing; NRT fires are not screened for static sources")
            _STATIC_SOURCES = set()
    la, lo = round(lat, 2), round(lon, 2)
    return any((round(la + i * 0.01, 2), round(lo + j * 0.01, 2)) in _STATIC_SOURCES
               for i in (-1, 0, 1) for j in (-1, 0, 1))


def _thin_detections(fires, n, seed):
    """One detection per ~5 km cell per day (one fire spans many pixels), shuffled
    with a fixed seed so the sample spreads across fires and days. Shared by the
    daily ingest and ml.backfill_matched so both choose fires the same way.
    Returns up to 4n candidates; callers stop at n accepted fires."""
    seen, uniq = set(), []
    for lat, lon, d in fires:
        cell = (round(lat / 0.05), round(lon / 0.05), d)
        if cell not in seen:
            seen.add(cell)
            uniq.append((lat, lon, d))
    random.Random(seed).shuffle(uniq)
    return uniq[: n * 4]


@ml_ingest_bp.route("/internal/ml/ingest", methods=["POST"])
def ingest():
    expected = os.getenv("INTERNAL_CRON_TOKEN", "")
    if not expected:
        return jsonify({"error": "INTERNAL_CRON_TOKEN not configured"}), 500
    if request.headers.get("X-Internal-Token", "") != expected:
        return jsonify({"error": "invalid X-Internal-Token"}), 401

    days = int(request.args.get("days", 1))
    # FIRMS window is [date, date+days). Default: INGEST_LAG_DAYS back, so the whole
    # ±3-day weather window is observed (not forecast) and in both weather sources.
    date = request.args.get("date") or (datetime.utcnow() - timedelta(days=INGEST_LAG_DAYS)).strftime("%Y-%m-%d")
    try:
        datetime.strptime(date, "%Y-%m-%d")
    except ValueError:
        return jsonify({"error": "date must be YYYY-MM-DD"}), 400
    try:
        fires, firms_lowconf = _fetch_firms(days, date)
    except Exception as e:
        logger.warning("FIRMS fetch failed: %s", e)
        return jsonify({"error": f"FIRMS fetch failed: {e}"}), 502

    acq = fires[0][2] if fires else request.args.get("date", "")

    # Positives get the same geographic rule as negatives. FIRMS is queried by
    # bounding box, and CA_BBOX is a rectangle that covers large parts of Nevada,
    # Arizona and the Pacific — so half of the "California" detections were not in
    # California, while no-fire points have been CA-land-masked since 2026-06-19.
    # That taught the model an inverted geographic prior (off-CA => fire in the
    # daily feed, off-CA => no-fire in the 2020 base). One rule, both classes.
    fires_on_land = [f for f in fires if on_ca_land(f[0], f[1])]
    fires_off_land = len(fires) - len(fires_on_land)
    eligible = [f for f in fires_on_land if not _is_static_source(f[0], f[1])]
    latest = _latest_aqua() if any(f[2] > TERRA_LAST_FIRE_DAY for f in eligible) else None
    blocked = set()
    if latest:
        # Equality is eligible: both providers include the 32-day lower bound.
        limit = (datetime.fromisoformat(latest) + timedelta(days=32)).date().isoformat()
        blocked = {day for _, _, day in eligible if day > max(limit, TERRA_LAST_FIRE_DAY)}
    fire_pts = _thin_detections([f for f in eligible if f[2] not in blocked], MAX_FIRE_PER_RUN, seed=date)

    # No-fire rows are MATCHED CONTROLS: the SAME point, one year earlier.
    #
    # They used to be uniform-random California points, which made the model
    # compare WHERE fires happen against WHERE random points land. Measured over
    # 1045 rows, that inverted three of the four physical priors — fire rows came
    # out MORE humid (34.9% vs 25.3%), cooler and calmer than the negatives — and
    # the monotonic constraint correctly refused to learn them, leaving humidity
    # with exactly zero influence on the shipped model.
    #
    # A within-location paired test over 120 fire points showed the priors hold
    # once terrain is fixed: at the SAME lat/lon a fire day is 32.7 points drier
    # (98% of locations, p=3e-37), 15.3 C hotter (97%) and 0.47 m/s windier (73%)
    # than a control day. Matching on location cancels terrain, vegetation type,
    # elevation and regional climate, so what the model learns is weather and
    # drought — which is what it is asked at inference time.
    #
    # Known limitation: without a FIRMS archive key we cannot confirm the pixel
    # did not also burn on that date a year earlier. Reburn of the same 250 m
    # pixel within a year is unlikely (the fuel is gone), but these are assumed
    # negatives, not verified ones.
    boundaries_ok = bool(_county_features())

    rows = []
    dropped = []
    cross_dropped = []
    fetch_failed = []
    retry_dates = set(blocked)
    cross_checked = 0
    single_source = 0
    truncated = False

    for label, budget in ((1, FIRE_BUDGET_SECONDS), (0, CONTROL_BUDGET_SECONDS)):
        # Controls pair with the fires actually accepted, so no control is orphaned.
        pts = fire_pts if label else [(r["lat"], r["lon"], _prior_year(r["acq_date"]))
                                      for r in rows if r["fire"] == 1]
        if not label:
            nofire_pts = pts
        start = time.monotonic()
        products = {(r["lat"], r["lon"], _prior_year(r["acq_date"])): evi_product_for(r["acq_date"])
                    for r in rows if r["fire"] == 1}  # controls: their fire's satellite
        for index, (lat, lon, acq_date) in enumerate(pts):
            if label and sum(r["fire"] for r in rows) >= MAX_FIRE_PER_RUN:
                break
            if time.monotonic() - start > budget:
                truncated = True
                # Controls follow accepted fire order. Queue their original fire
                # dates, never the prior-year observation dates.
                if label:
                    retry_dates.update(day for _, _, day in pts[index:] if day)
                else:
                    retry_dates.update(r["acq_date"] for r in rows[index:] if r["fire"] == 1)
                break
            if not acq_date:
                continue
            try:
                raw = {}
                feats, n_sources = _features_for_historical(lat, lon, acq_date, raw=raw, deadline=start + budget,
                                                           evi_product=evi_product_for(acq_date) if label
                                                           else products[(lat, lon, acq_date)])
            except CrossSourceMismatch as e:
                logger.warning("ingest row cross-source mismatch @ %.3f,%.3f: %s", lat, lon, e)
                cross_dropped.append({"lat": round(lat, 5), "lon": round(lon, 5), "reason": str(e)})
                continue
            except Exception as e:
                logger.warning("feature fetch failed @ %.3f,%.3f: %s", lat, lon, e)
                # Surfaced in the response: these failures were invisible without server logs.
                if label:
                    retry_dates.add(acq_date)
                else:
                    retry_dates.update(r["acq_date"] for r in rows if r["fire"] == 1 and
                                       (r["lat"], r["lon"], _prior_year(r["acq_date"])) == (lat, lon, acq_date))
                fetch_failed.append({"category": str(e) if isinstance(e, VegetationUnavailable) else type(e).__name__,
                                     "fire": label, "lat": round(lat, 5), "lon": round(lon, 5),
                                     "reason": f"{type(e).__name__}: {e}"[:200]})
                continue
            row = {
                "lat": round(lat, 5), "lon": round(lon, 5), "acq_date": acq_date,
                **feats, "fire": label,
                "source": "firms_viirs" if label else "matched_control",
                # provenance for the Weather App Plan file; the matched file's header ignores these
                "sensor": "VIIRS", "pixel_m": 375, "n_weather_sources": n_sources,
                "weather_method": WEATHER_METHOD, **{c: raw.get(c) for c in RAW_WEATHER_COLS},
            }
            # Data-quality gate: only clean rows are returned for appending.
            issue = _row_quality_issue(row)
            if issue:
                logger.warning("ingest row dropped @ %.3f,%.3f: %s", lat, lon, issue)
                dropped.append({"lat": row["lat"], "lon": row["lon"], "reason": issue})
                continue
            if n_sources == 1:
                single_source += 1
            else:
                cross_checked += 1
            rows.append(row)

    # quality_ok is informational for the caller/alerting: false when nothing
    # clean came through, or when the majority of computed rows failed the gate
    # (a signal that an upstream feed is degraded — the workflow can surface it).
    computed = len(rows) + len(dropped)
    quality_ok = computed > 0 and len(dropped) <= computed * 0.5

    # Per-class counts, so a collapsed no-fire class is visible in the response
    # instead of only showing up months later as a class-imbalanced training set.
    # Complete pairs only (as in ml.backfill_matched): a fire whose control failed
    # would otherwise enter training with no matched negative.
    paired = {(r["lat"], r["lon"], r["acq_date"]) for r in rows if r["fire"] == 0}
    rows = [r for r in rows if r["fire"] == 0 or (r["lat"], r["lon"], _prior_year(r["acq_date"])) in paired]
    n_fire = sum(1 for r in rows if r["fire"] == 1)
    return jsonify({"ok": True, "fires_seen": len(fires),
                    "fires_off_ca_land": fires_off_land, "candidates": len(fire_pts),
                    "firms_lowconf_dropped": firms_lowconf, "count": len(rows),
                    "fire_rows": n_fire, "nofire_rows": len(rows) - n_fire,
                    "nofire_target": len(nofire_pts), "nofire_sampled": len(nofire_pts),
                    "boundaries_ok": boundaries_ok,
                    "dropped": len(dropped), "dropped_detail": dropped[:20],
                    "cross_source_checked": cross_checked,
                    "cross_source_dropped": len(cross_dropped),
                    "single_source_weather": single_source,
                    "cross_source_detail": cross_dropped[:20],
                    "retry_dates": sorted(retry_dates), "latest_imagery": latest,
                    "imagery_blocked": bool(blocked and not fire_pts), "blocked_dates": sorted(blocked),
                    "fetch_failed": len(fetch_failed), "fetch_failed_detail": fetch_failed[:20],
                    "quality_ok": quality_ok, "truncated": truncated,
                    "columns": WEATHERAPP_COLS, "rows": rows}), 200


# Who gets notified when the weekly auto-promote ships a new model.
PROMOTION_EMAIL_TO = os.getenv("MODEL_PROMOTION_EMAIL", "ido.the.cohen@gmail.com")


def _send_promotion_email(details: dict):
    """Email the model owner that the weekly gate promoted a new model. Direct
    Resend SDK call, same pattern as the alert emails."""
    try:
        import resend
    except ImportError:
        return None, "resend SDK missing"
    api_key = os.getenv("RESEND_API_KEY", "")
    sender_email = os.getenv("SENDER_EMAIL", "alerts@firescope.dev")
    sender_name = os.getenv("SENDER_NAME", "FireScope Alerts")
    if not api_key:
        return None, "RESEND_API_KEY not set"
    resend.api_key = api_key

    when = str(details.get("when", ""))
    dataset = str(details.get("dataset", "?"))
    rows = details.get("rows", "?")
    auroc = details.get("auroc")
    brier = details.get("brier")
    reasons = details.get("reasons", "")
    log = str(details.get("log", "")).strip()

    metric_line = ""
    if auroc is not None or brier is not None:
        metric_line = (
            f'<p style="margin:0 0 8px;font-size:14px;">Held-out '
            f'<strong>AUROC {auroc}</strong>, <strong>Brier {brier}</strong>.</p>'
        )
    log_block = (
        f'<pre style="background:#f6f8fa;border:1px solid #e5e7eb;border-radius:6px;'
        f'padding:12px;font-size:12px;white-space:pre-wrap;color:#111827;">{html_escape(log)}</pre>'
        if log else ""
    )
    html = (
        f'<div style="font-family:Arial,Helvetica,sans-serif;color:#111827;max-width:640px;">'
        f'<h2 style="margin:0 0 6px;font-size:18px;">FireScope model auto-promoted</h2>'
        f'<p style="margin:0 0 12px;font-size:13px;color:#6b7280;">The weekly gate accepted a new '
        f'candidate and it is now the live wildfire-risk model.</p>'
        f'<p style="margin:0 0 8px;font-size:14px;">Promoted at <strong>{html_escape(when)}</strong> '
        f'on dataset <strong>{html_escape(dataset)}</strong> ({rows} rows).</p>'
        f'{metric_line}'
        f'<p style="margin:0 0 8px;font-size:14px;">Gate: {html_escape(str(reasons))}</p>'
        f'{log_block}'
        f'<p style="margin:14px 0 0;font-size:12px;color:#6b7280;">It passed both the physics '
        f'(monotonicity) check and the AUROC/Brier non-regression check. To roll back, restore the '
        f'previous model from <code>backend/ml/models/archive/</code>.</p>'
        f'</div>'
    )
    text = (
        f"FireScope model auto-promoted at {when}\n"
        f"Dataset: {dataset} ({rows} rows)\n"
        f"AUROC: {auroc}  Brier: {brier}\n"
        f"Gate: {reasons}\n\n{log}\n"
    )
    try:
        resp = resend.Emails.send({
            "from": f"{sender_name} <{sender_email}>",
            "to": [PROMOTION_EMAIL_TO],
            "subject": f"FireScope: AI model auto-promoted ({when[:10] or 'weekly'})",
            "html": html,
            "text": text,
        })
        return resp.get("id"), None
    except Exception as e:
        logger.warning("promotion email failed: %s", e)
        return None, str(e)


@ml_ingest_bp.route("/internal/ml/promotion-email", methods=["POST"])
def promotion_email():
    """Called by the weekly auto-promote workflow ONLY when a promotion happened.
    Emails the model owner the promotion details."""
    expected = os.getenv("INTERNAL_CRON_TOKEN", "")
    if not expected:
        return jsonify({"error": "INTERNAL_CRON_TOKEN not configured"}), 500
    if request.headers.get("X-Internal-Token", "") != expected:
        return jsonify({"error": "invalid X-Internal-Token"}), 401
    details = request.get_json(silent=True) or {}
    msg_id, err = _send_promotion_email(details)
    if err:
        return jsonify({"ok": False, "error": err}), 502
    return jsonify({"ok": True, "id": msg_id, "to": PROMOTION_EMAIL_TO}), 200


def _send_data_health_email(report: dict):
    """Email a Layer-2 data-health alert. Distinguishes a feed-corruption signal
    (high outlier rate — urgent) from distribution drift (usually seasonal —
    informational)."""
    try:
        import resend
    except ImportError:
        return None, "resend SDK missing"
    api_key = os.getenv("RESEND_API_KEY", "")
    sender_email = os.getenv("SENDER_EMAIL", "alerts@firescope.dev")
    sender_name = os.getenv("SENDER_NAME", "FireScope Alerts")
    if not api_key:
        return None, "RESEND_API_KEY not set"
    resend.api_key = api_key

    o_rate = report.get("outlier_rate", 0.0)
    o_thresh = report.get("outlier_rate_threshold", 0.10)
    drifted = report.get("drifted_features", [])
    drift = report.get("drift", {})

    dead = report.get("dead_features", [])
    parts = []
    if dead:
        parts.append(
            f'<p style="margin:0 0 10px;font-size:14px;color:#b91c1c;"><strong>&#9888; Dead / constant feature(s): '
            f'{html_escape(", ".join(dead))}.</strong> One or more features are flatlined in the recent window '
            f'(a single value dominates) &mdash; usually a broken upstream field. These rows are excluded from '
            f'training by the sanity check, but the feed should be fixed.</p>'
        )
    if o_rate > o_thresh:
        parts.append(
            f'<p style="margin:0 0 10px;font-size:14px;color:#b91c1c;"><strong>&#9888; Feed quality issue.</strong> '
            f'{o_rate*100:.1f}% of recent rows are statistical outliers vs the training distribution '
            f'(threshold {o_thresh*100:.0f}%). This usually means an upstream feed is returning '
            f'plausible-but-wrong values &mdash; worth investigating before the next promotion.</p>'
        )
    if drifted:
        rows_html = "".join(
            f'<tr><td style="padding:3px 10px;font-size:13px;font-family:Arial">{html_escape(f)}</td>'
            f'<td style="padding:3px 10px;font-size:13px;font-family:Arial">PSI {drift[f]["psi"]}</td></tr>'
            for f in drifted
        )
        parts.append(
            f'<p style="margin:0 0 6px;font-size:14px;color:#92400e;"><strong>&#8505; Distribution drift.</strong> '
            f'These features have shifted vs earlier ingest (PSI &gt; {report.get("psi_threshold", 0.25)}):</p>'
            f'<table role="presentation" style="border-collapse:collapse;margin:0 0 10px;">{rows_html}</table>'
            f'<p style="margin:0 0 10px;font-size:13px;color:#6b7280;">Drift is often just seasonal change. '
            f'The scheduled weekly check is a dry-run. Investigate if a feature shifts '
            f'unexpectedly or alongside the feed-quality warning above.</p>'
        )
    # A few random recent rows to eyeball (#4).
    sample = report.get("sample", []) or []
    sample_html = ""
    if sample:
        cols = ["acq_date", "fire", "source", "evi", "wind", "humidity", "elevation", "kbdi"]
        head = "".join(f'<th style="padding:3px 8px;text-align:left;font-size:11px;color:#6b7280;">{c}</th>' for c in cols)
        body = ""
        for r in sample:
            body += "<tr>" + "".join(
                f'<td style="padding:3px 8px;font-size:11px;border-top:1px solid #eee;">{html_escape(r.get(c, ""))}</td>'
                for c in cols) + "</tr>"
        sample_html = (
            '<p style="margin:14px 0 4px;font-size:13px;color:#374151;"><strong>Random sample of recent rows</strong> '
            '(eyeball check):</p>'
            f'<table role="presentation" style="border-collapse:collapse;width:100%;"><tr>{head}</tr>{body}</table>'
        )
    html = (
        f'<div style="font-family:Arial,Helvetica,sans-serif;color:#111827;max-width:680px;">'
        f'<h2 style="margin:0 0 6px;font-size:18px;">FireScope training-data health</h2>'
        f'<p style="margin:0 0 12px;font-size:13px;color:#6b7280;">Layer-2 statistical check on the '
        f'rolling ingest from {html_escape(report.get("monitors", "unknown"))} ({report.get("recent_rows","?")} recent rows vs '
        f'{report.get("earlier_rows","?")} earlier; outliers vs '
        f'{report.get("base_rows",0)+report.get("daily_rows",0)} training rows).</p>'
        f'{"".join(parts)}'
        f'{sample_html}'
        f'<pre style="background:#f6f8fa;border:1px solid #e5e7eb;border-radius:6px;padding:12px;'
        f'font-size:11px;white-space:pre-wrap;margin-top:12px;">{html_escape(json.dumps(report, indent=2))}</pre>'
        f'</div>'
    )
    try:
        flags = []
        if report.get("recent_rows") == 0:
            flags.append("no usable rows")
        if report.get("class_balance_ok") is False:
            flags.append("class imbalance")
        if dead:
            flags.append(f"dead:{'/'.join(dead)}")
        if o_rate > o_thresh:
            flags.append("feed-quality")
        if drifted:
            flags.append(f"drift:{'/'.join(drifted)}")
        subject = "FireScope data health: " + (", ".join(flags) if flags else "ok")
        resp = resend.Emails.send({
            "from": f"{sender_name} <{sender_email}>",
            "to": [PROMOTION_EMAIL_TO],
            "subject": subject[:120],
            "html": html,
            "text": json.dumps(report, indent=2),
        })
        return resp.get("id"), None
    except Exception as e:
        logger.warning("data-health email failed: %s", e)
        return None, str(e)


@ml_ingest_bp.route("/internal/ml/data-health", methods=["POST"])
def data_health():
    """Layer-2 data-quality monitor: outlier rate + distribution drift over the
    rolling ingest. Emails the owner when unhealthy (unless ?notify=0). Returns
    the full report so the caller (weekly workflow) can log it."""
    expected = os.getenv("INTERNAL_CRON_TOKEN", "")
    if not expected:
        return jsonify({"error": "INTERNAL_CRON_TOKEN not configured"}), 500
    if request.headers.get("X-Internal-Token", "") != expected:
        return jsonify({"error": "invalid X-Internal-Token"}), 401

    try:
        from ml.data_quality import health_report
    except Exception as e:
        return jsonify({"error": f"data_quality import failed: {e}"}), 500

    report = health_report()
    notify = request.args.get("notify", "1") != "0"
    # digest=1 forces a weekly summary email even when healthy (so you always get
    # the row sample to eyeball); otherwise we only email when something's wrong.
    digest = request.args.get("digest", "0") == "1"
    emailed, email_err = False, None
    if notify and (digest or not report.get("healthy", True)):
        _id, email_err = _send_data_health_email(report)
        emailed = _id is not None
    return jsonify({"ok": True, "emailed": emailed, "email_error": email_err,
                    "report": report}), 200


def _send_alert_email(subject: str, message: str):
    """Generic ops alert to the model owner (feed outages, low backtest recall,
    feature mismatches). Same Resend path as the other notifications."""
    try:
        import resend
    except ImportError:
        return None, "resend SDK missing"
    api_key = os.getenv("RESEND_API_KEY", "")
    sender_email = os.getenv("SENDER_EMAIL", "alerts@firescope.dev")
    sender_name = os.getenv("SENDER_NAME", "FireScope Alerts")
    if not api_key:
        return None, "RESEND_API_KEY not set"
    resend.api_key = api_key
    html = (
        f'<div style="font-family:Arial,Helvetica,sans-serif;color:#111827;max-width:640px;">'
        f'<h2 style="font-size:17px;margin:0 0 8px;">{html_escape(subject)}</h2>'
        f'<pre style="background:#f6f8fa;border:1px solid #e5e7eb;border-radius:6px;padding:12px;'
        f'font-size:12px;white-space:pre-wrap;">{html_escape(message)}</pre></div>'
    )
    try:
        resp = resend.Emails.send({
            "from": f"{sender_name} <{sender_email}>",
            "to": [PROMOTION_EMAIL_TO],
            "subject": ("FireScope: " + subject)[:120],
            "html": html, "text": message,
        })
        return resp.get("id"), None
    except Exception as e:
        logger.warning("alert email failed: %s", e)
        return None, str(e)


@ml_ingest_bp.route("/internal/ml/weather-skill", methods=["POST"])
def weather_skill():
    """Weekly quality gate: score each weather source and the production blend
    against stations, and check that recent training rows are complete pairs.
    Emails the owner and returns 200 with healthy=false when anything is off."""
    import hmac
    if not hmac.compare_digest(request.headers.get("X-Internal-Token", ""), os.getenv("INTERNAL_CRON_TOKEN") or "\0"):
        return jsonify({"error": "invalid X-Internal-Token"}), 401
    from ml.weather_skill import skill_report, dataset_report
    date = request.args.get("date") or (datetime.utcnow() - timedelta(days=INGEST_LAG_DAYS + 1)).strftime("%Y-%m-%d")
    report = {"weather": skill_report(date),
              "dataset": dataset_report(os.path.join(os.path.dirname(__file__), "..", "ml", "training_data", "california_matched.csv"))}
    problems = report["weather"]["problems"] + report["dataset"]["problems"]
    report["healthy"] = not problems
    if problems:
        _send_alert_email("training data quality gate failed", json.dumps(report, indent=2, default=str))
    return jsonify(report), 200


@ml_ingest_bp.route("/internal/ml/alert", methods=["POST"])
def alert():
    """Generic ops alert (#3 feed-outage etc.). Body: {subject, message}."""
    expected = os.getenv("INTERNAL_CRON_TOKEN", "")
    if not expected:
        return jsonify({"error": "INTERNAL_CRON_TOKEN not configured"}), 500
    if request.headers.get("X-Internal-Token", "") != expected:
        return jsonify({"error": "invalid X-Internal-Token"}), 401
    body = request.get_json(silent=True) or {}
    mid, err = _send_alert_email(str(body.get("subject", "alert")), str(body.get("message", "")))
    if err:
        return jsonify({"ok": False, "error": err}), 502
    return jsonify({"ok": True, "id": mid}), 200


# Backtest (#5): of recent REAL fires, what fraction did the live model rate
# High+ beforehand? A recall sanity check on the model that's actually serving.
BACKTEST_RECALL_THRESHOLD = 0.5
BACKTEST_BUDGET_SECONDS = 45


@ml_ingest_bp.route("/internal/ml/backtest", methods=["POST"])
def backtest():
    expected = os.getenv("INTERNAL_CRON_TOKEN", "")
    if not expected:
        return jsonify({"error": "INTERNAL_CRON_TOKEN not configured"}), 500
    if request.headers.get("X-Internal-Token", "") != expected:
        return jsonify({"error": "invalid X-Internal-Token"}), 401

    days = int(request.args.get("days", 3))
    try:
        fires, _ = _fetch_firms(days)
    except Exception as e:
        return jsonify({"error": f"FIRMS fetch failed: {e}"}), 502
    try:
        from ml.inference import predict_from_features
    except Exception as e:
        return jsonify({"error": f"inference import failed: {e}"}), 500

    start = time.monotonic()
    scores = []
    for lat, lon, acq in fires[:30]:
        if time.monotonic() - start > BACKTEST_BUDGET_SECONDS:
            break
        try:
            # Score with weather AT the fire's date (archive), not current weather,
            # so the recall metric reflects conditions the fire actually burned in.
            f = _features_for_date(lat, lon, acq)
            r = predict_from_features(f["evi"], f["air_temp_encoded"], f["wind"],
                                      f["humidity"], f["elevation"], f["kbdi"])
            scores.append(float(r["risk_score"]))
        except Exception:
            continue

    n = len(scores)
    if n == 0:
        return jsonify({"ok": True, "report": {"n": 0, "note": "no recent fires to score"}}), 200
    recall_high = sum(1 for s in scores if s >= 0.40) / n
    report = {
        "n": n,
        "recall_at_high": round(recall_high, 3),
        "recall_at_moderate": round(sum(1 for s in scores if s >= 0.20) / n, 3),
        "avg_risk_on_real_fires": round(sum(scores) / n, 3),
        "recall_threshold": BACKTEST_RECALL_THRESHOLD,
    }
    healthy = recall_high >= BACKTEST_RECALL_THRESHOLD
    emailed = False
    if request.args.get("notify", "1") != "0" and not healthy:
        msg = (json.dumps(report, indent=2) +
               f"\n\nThe live model rated only {recall_high*100:.0f}% of {n} recent real fires as "
               f"High+ risk beforehand (threshold {BACKTEST_RECALL_THRESHOLD*100:.0f}%). "
               f"This suggests the model is under-calling real fire conditions — worth investigating "
               f"the features or training data.")
        _id, _ = _send_alert_email("model backtest: low recall on recent fires", msg)
        emailed = _id is not None
    return jsonify({"ok": True, "healthy": healthy, "emailed": emailed, "report": report}), 200


# Model staleness (#7): the failure that started this — the gate rejected six
# consecutive retrains and the live model sat unchanged for eight weeks while the
# weekly job reported success every Sunday. Nothing watched the one number that
# mattered: how old the serving model is. A rejection is normal; a run of them,
# or a model that has not moved in weeks, is a stuck pipeline.
MODEL_MAX_AGE_DAYS = 21
MAX_CONSECUTIVE_NON_PROMOTIONS = 3
_MODEL_META = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "ml", "models", "model_metadata.json")
_RETRAIN_LOG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "ml", "models", "RETRAIN_LOG.md")


def _model_staleness():
    """Age of the serving model and how many gate runs in a row failed to ship
    one. Returns a JSON-able report; never raises."""
    import datetime as _dt

    trained_at, age_days = None, None
    try:
        with open(_MODEL_META) as f:
            trained_at = str(json.load(f)["trained_at"])
        t = _dt.datetime.strptime(trained_at[:10], "%Y-%m-%d")
        age_days = (_dt.datetime.utcnow() - t).days
    except Exception as e:
        logger.warning("model metadata unreadable: %s", e)

    streak, verdicts = 0, []
    try:
        with open(_RETRAIN_LOG) as f:
            verdicts = re.findall(r"^## .+ — (PROMOTED|REJECTED|HELD)", f.read(), re.M)
        for v in reversed(verdicts):
            if v == "PROMOTED":
                break
            streak += 1
    except Exception as e:
        logger.warning("retrain log unreadable: %s", e)

    too_old = age_days is not None and age_days > MODEL_MAX_AGE_DAYS
    stuck = streak >= MAX_CONSECUTIVE_NON_PROMOTIONS
    return {
        "trained_at": trained_at,
        "age_days": age_days,
        "max_age_days": MODEL_MAX_AGE_DAYS,
        "consecutive_non_promotions": streak,
        "max_consecutive_non_promotions": MAX_CONSECUTIVE_NON_PROMOTIONS,
        "gate_decisions": verdicts[-8:],
        "model_too_old": too_old,
        "gate_stuck": stuck,
        "healthy": not (too_old or stuck),
    }


@ml_ingest_bp.route("/internal/ml/model-staleness", methods=["POST"])
def model_staleness():
    expected = os.getenv("INTERNAL_CRON_TOKEN", "")
    if not expected:
        return jsonify({"error": "INTERNAL_CRON_TOKEN not configured"}), 500
    if request.headers.get("X-Internal-Token", "") != expected:
        return jsonify({"error": "invalid X-Internal-Token"}), 401

    report = _model_staleness()
    emailed = False
    if request.args.get("notify", "1") != "0" and not report["healthy"]:
        bits = []
        if report["model_too_old"]:
            bits.append(f"The legacy point model is {report['age_days']} days old "
                        f"(trained {report['trained_at']}); the threshold is "
                        f"{MODEL_MAX_AGE_DAYS} days.")
        if report["gate_stuck"]:
            bits.append(f"The legacy point model log shows no promotion for "
                        f"{report['consecutive_non_promotions']} runs in a row "
                        f"({', '.join(report['gate_decisions'])}).")
        bits.append("The scheduled weekly check is a dry-run. It cannot promote a candidate. "
                    "This report measures the legacy point model, not the v4 risk grid. Check the weekly workflow log for dry-run decisions.")
        _id, _ = _send_alert_email("Legacy point model staleness",
                                   json.dumps(report, indent=2) + "\n\n" + " ".join(bits))
        emailed = _id is not None
    return jsonify({"ok": True, "healthy": report["healthy"],
                    "emailed": emailed, "report": report}), 200


# Feature audit (#6): cross-validate CACHED elevation against an independent DEM
# (Open-Meteo elevation API). Elevation is static, so a large disagreement means
# a corrupt cached tile or a bad source. EVI/KBDI have no easy second provider,
# so they are NOT cross-validated here (honest scope).
_OPEN_METEO_ELEV = "https://api.open-meteo.com/v1/elevation"
FEATURE_AUDIT_ELEV_TOL = 120.0  # meters; DEMs agree well within this for terrain


def _elevation_second(lat, lon):
    try:
        from data.open_meteo import prepare  # paid key: customer host + counted (free tier: unchanged)
        r = requests.get(*prepare(_OPEN_METEO_ELEV, {"latitude": lat, "longitude": lon}, "ingest"), timeout=6)
        r.raise_for_status()
        return float(r.json()["elevation"][0])
    except Exception:
        return None


@ml_ingest_bp.route("/internal/ml/feature-audit", methods=["POST"])
def feature_audit():
    expected = os.getenv("INTERNAL_CRON_TOKEN", "")
    if not expected:
        return jsonify({"error": "INTERNAL_CRON_TOKEN not configured"}), 500
    if request.headers.get("X-Internal-Token", "") != expected:
        return jsonify({"error": "invalid X-Internal-Token"}), 401

    rng = random.Random(20260619)
    lon0, lat0, lon1, lat1 = CA_BBOX
    checked, mismatches = [], []
    tries = 0
    start = time.monotonic()
    while len(checked) < 8 and tries < 4000 and time.monotonic() - start < 40:
        tries += 1
        la, lo = rng.uniform(lat0, lat1), rng.uniform(lon0, lon1)
        if not on_ca_land(la, lo):
            continue
        try:
            cached = float(get_feature(la, lo, "elevation"))
        except Exception:
            continue
        second = _elevation_second(la, lo)
        if second is None:
            continue
        rec = {"lat": round(la, 4), "lon": round(lo, 4),
               "cached": round(cached, 1), "independent": round(second, 1),
               "diff": round(abs(cached - second), 1)}
        checked.append(rec)
        if abs(cached - second) > FEATURE_AUDIT_ELEV_TOL:
            mismatches.append(rec)

    report = {"checked": len(checked), "mismatches": len(mismatches),
              "tolerance_m": FEATURE_AUDIT_ELEV_TOL, "detail": mismatches,
              "note": "elevation cross-validated vs Open-Meteo DEM; EVI/KBDI not cross-validated"}
    emailed = False
    if request.args.get("notify", "1") != "0" and mismatches:
        _id, _ = _send_alert_email("feature audit: cached elevation mismatch", json.dumps(report, indent=2))
        emailed = _id is not None
    return jsonify({"ok": True, "healthy": not mismatches, "emailed": emailed, "report": report}), 200
