"""Daily station truth for California (D13b, Ido 2026-11-29: daily data for every input, as many
stations as possible). Free, no-account, public-domain US government networks:

  IEM daily summaries   CA_ASOS (airports), CA_RWIS (Caltrans road weather), CA_DCP (NOAA HADS
                        hydro/climate gauges), CA_COOP (NWS cooperative observers)
  FEMS RAWS             USFS fire-weather stations (436 in data/stations/ca_raws.csv). The public API
                        only serves the last 14 days, so pulling daily is what builds the history.

One row per station per Pacific day, SI units, the same daily definitions as ml/station_truth.py:
tmax_c, tmin_c, precip_mm, rh_min, rh_mean, wind_max_ms, gust_max_ms, and from RAWS hourly data
also offshore_max_ms and vpd_max_kpa.

  python -m ml.station_daily --date 2026-11-28 --out stations_2026-11-28.csv
"""
import argparse
import csv
import datetime as dt
import io
import math
import os
import time

import requests

IEM_DAILY = "https://mesonet.agron.iastate.edu/cgi-bin/request/daily.py"
IEM_NETWORK = "https://mesonet.agron.iastate.edu/geojson/network/{}.geojson"
FEMS = "https://fems.fs2c.usda.gov/api/climatology/download-weather"
NETWORKS = ("CA_ASOS", "CA_RWIS", "CA_DCP", "CA_COOP")
RAWS_LIST = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "stations", "ca_raws.csv")
UA = {"User-Agent": "FireScope-research/1.0"}
COLS = ["date", "network", "station", "lat", "lon", "elev_m", "tmax_c", "tmin_c", "precip_mm", "rh_min", "rh_mean",
        "wind_max_ms", "gust_max_ms", "offshore_max_ms", "vpd_max_kpa", "n_obs", "qc_dropped", "qc_flags"]
# Daily QC (2026-11-29). Range limits as ml/station_truth.RANGE; a value far from the median of its
# neighbours (>= 3 stations within 60 km and 300 m of elevation) is blanked and named in qc_flags.
# Caught on the first run: RAWS 40105 read 36.7 C max / 31.1 C min in late November while its 26
# neighbours' median max was 15.6 C (a biased sensor all day, which an hourly spike filter misses).
DAILY_RANGE = {"tmax_c": (-40, 55), "tmin_c": (-40, 55), "rh_min": (1, 100), "rh_mean": (1, 100),
               "wind_max_ms": (0, 60), "gust_max_ms": (0, 75), "precip_mm": (0, 500)}
# Neighbour checks remove real weather in California's terrain and coast (first run, 424 RAWS):
# islands and fog sites are legitimately more humid than mainland neighbours, ridge and valley gusts
# legitimately differ by 20 m/s in wind events (the signal the model needs), and night inversions
# reverse lapse-rate adjustments. So the only neighbour rule is a gross all-day temperature fault:
# max AND min both > 15 C from the raw median of >= 3 stations within 60 km (RAWS 40105: 36.7 / 31.1 C
# in late November, 21 / 29 C off). Everything else is caught by range limits and the hourly rules.
TEMP_FAULT_C = 15.0
BUDDY_KM, BUDDY_MIN = 60.0, 3
KT, MPH = 0.514444, 0.44704


def _get(url, params, tries=6):
    """GET with polite backoff: IEM answers 'Too many requests' when hit quickly."""
    why = []  # 2026-12-07: FEMS failed twice from GitHub with no reason logged; keep each try's answer
    for k in range(tries):
        try:
            r = requests.get(url, params=params, headers=UA, timeout=180)
            if r.status_code == 200 and "Too many requests" not in r.text[:200]:
                return r.text
            why.append(f"HTTP {r.status_code}: {r.text[:80]!r}")
        except requests.RequestException as e:
            why.append(type(e).__name__)
        time.sleep(30 * (k + 1))
    raise RuntimeError(f"{url} failed after {tries} tries: {'; '.join(why)}")


def _f(x):
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def iem_network(net, day):
    meta = {}
    for f in __import__("json").loads(_get(IEM_NETWORK.format(net), {}))["features"]:
        lo, la = f["geometry"]["coordinates"][:2]
        meta[f["properties"]["sid"]] = (round(la, 5), round(lo, 5), _f(f["properties"].get("elevation")))
    y, m, d = day.split("-")
    text = _get(IEM_DAILY, [("network", net), ("stations", "_ALL"), ("year1", y), ("month1", m), ("day1", d),
                            ("year2", y), ("month2", m), ("day2", d), ("na", "blank"), ("format", "csv")]
                + [("var", v) for v in ("max_temp_f", "min_temp_f", "precip_in", "min_rh", "avg_rh",
                                        "max_wind_speed_kts", "max_wind_gust_kts")])
    out = []
    for r in csv.DictReader(io.StringIO(text)):
        la, lo, el = meta.get(r["station"], (None, None, None))
        f2c = lambda x: None if _f(x) is None else round((_f(x) - 32) * 5 / 9, 2)
        row = {"date": day, "network": net, "station": r["station"], "lat": la, "lon": lo, "elev_m": el,
               "tmax_c": f2c(r.get("max_temp_f")), "tmin_c": f2c(r.get("min_temp_f")),
               "precip_mm": None if _f(r.get("precip_in")) is None else round(_f(r["precip_in"]) * 25.4, 2),
               "rh_min": _f(r.get("min_rh")), "rh_mean": _f(r.get("avg_rh")),
               "wind_max_ms": None if _f(r.get("max_wind_speed_kts")) is None else round(_f(r["max_wind_speed_kts"]) * KT, 2),
               "gust_max_ms": None if _f(r.get("max_wind_gust_kts")) is None else round(_f(r["max_wind_gust_kts"]) * KT, 2)}
        if any(row[c] is not None for c in COLS[5:12]):
            out.append(row)
    return out


def _vpd(t_c, rh):
    return 0.6108 * math.exp(17.27 * t_c / (t_c + 237.3)) * (1 - rh / 100)


def raws_daily(hourly_rows, day):
    """Hourly FEMS rows for one Pacific day -> one daily row per station (pure; unit-tested)."""
    from routes.ml_ingest import OFFSHORE_FROM_DEG
    from ml.station_truth import MIN_OBS, _qc
    by = {}
    for r in hourly_rows:
        by.setdefault(r["StationId"], []).append(r)
    out = []
    for sid, rows in by.items():
        rows = sorted(rows, key=lambda r: r.get("DateTime", ""))
        # hourly QC, the training rules (ml/station_truth._qc): range, then single-reading spikes
        series = {"temperature_celsius": [(i, (_f(r.get("Temperature(F)")) - 32) * 5 / 9) for i, r in enumerate(rows)
                                          if _f(r.get("Temperature(F)")) is not None],
                  "humidity": [(i, _f(r.get("RelativeHumidity(%)"))) for i, r in enumerate(rows) if _f(r.get("RelativeHumidity(%)")) is not None],
                  "wind_speed": [(i, _f(r.get("WindSpeed(mph)")) * MPH) for i, r in enumerate(rows) if _f(r.get("WindSpeed(mph)")) is not None]}
        kept, dropped = {}, 0
        for k, obs in series.items():
            kk, dd = _qc(k, obs)
            kept[k] = {i for i, _ in kk}
            dropped += len(dd)
        for i, r in enumerate(rows):  # blank dropped hourly readings so every daily value below uses only kept ones
            if i not in kept["temperature_celsius"]:
                r["Temperature(F)"] = ""
            if i not in kept["humidity"]:
                r["RelativeHumidity(%)"] = ""
            if i not in kept["wind_speed"]:
                r["WindSpeed(mph)"] = ""
        t = [_f(r.get("Temperature(F)")) for r in rows]
        t = [(x - 32) * 5 / 9 for x in t if x is not None]
        rh = [_f(r.get("RelativeHumidity(%)")) for r in rows]
        ws = [(_f(r.get("WindSpeed(mph)")), _f(r.get("WindAzimuth(degrees)"))) for r in rows]
        gs = [_f(r.get("GustSpeed(mph)")) for r in rows]
        pr = [_f(r.get("Precipitation(in)")) for r in rows]
        vpd = [_vpd((_f(r.get("Temperature(F)")) - 32) * 5 / 9, _f(r.get("RelativeHumidity(%)")))
               for r in rows if _f(r.get("Temperature(F)")) is not None and _f(r.get("RelativeHumidity(%)")) is not None]
        off = [s * MPH * math.cos(math.radians(a - OFFSHORE_FROM_DEG)) for s, a in ws if s is not None and a is not None]
        rhv = [x for x in rh if x is not None]
        speeds = [s * MPH for s, _ in ws if s is not None]
        gusts = [g * MPH for g in gs if g is not None] + speeds  # a missing gust means "not gusty"
        full = len(t) >= MIN_OBS  # same completeness rule as the training station truth
        stuck = full and max(t) == min(t)
        if not full or stuck:
            t, vpd = [], []
        if len(rhv) < MIN_OBS or (rhv and max(rhv) == min(rhv)):
            rhv = []
        out.append({"date": day, "network": "RAWS", "station": sid, "lat": None, "lon": None, "elev_m": None,
                    "qc_dropped": dropped,
                    "tmax_c": round(max(t), 2) if t else None, "tmin_c": round(min(t), 2) if t else None,
                    "precip_mm": round(sum(x for x in pr if x is not None) * 25.4, 2) if any(x is not None for x in pr) else None,
                    "rh_min": min(rhv) if rhv else None, "rh_mean": round(sum(rhv) / len(rhv), 1) if rhv else None,
                    "wind_max_ms": round(max(speeds), 2) if speeds else None,
                    "gust_max_ms": round(max(gusts), 2) if gusts else None,
                    "offshore_max_ms": round(max(off), 2) if off else None,
                    "vpd_max_kpa": round(max(vpd), 3) if vpd else None, "n_obs": len(rows)})
    return out


def fems_raws(day, batch=50):
    from zoneinfo import ZoneInfo
    stations = list(csv.DictReader(open(RAWS_LIST)))
    meta = {s["station_id"]: (float(s["latitude"]), float(s["longitude"])) for s in stations}
    pac = ZoneInfo("America/Los_Angeles")
    d0 = dt.datetime.fromisoformat(day).replace(tzinfo=pac)
    start = d0.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    end = (d0 + dt.timedelta(days=1)).astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = []
    ids = list(meta)
    for i in range(0, len(ids), batch):
        text = _get(FEMS, {"dataset": "observation", "dataIncrement": "hourly", "stationtypes": "RAWS(SATNFDRS)",
                           "stationIds": ",".join(ids[i:i + batch]), "startDate": start, "endDate": end,
                           "dataFormat": "csv"})
        # FEMS includes both endpoints. Count midnight only in the Pacific day it starts.
        rows += [r for r in csv.DictReader(io.StringIO(text))
                 if r.get("StationId") and start <= r["DateTime"] < end]
        time.sleep(2)
    out = raws_daily(rows, day)
    elev = {s["station_id"]: _f(s["elevation"]) for s in stations}
    for r in out:
        r["lat"], r["lon"] = meta.get(str(r["station"]), (None, None))
        e = elev.get(str(r["station"]))
        r["elev_m"] = None if e is None else round(e * 0.3048, 1)  # list is in feet
    return out


def qc_daily(rows):
    """Range limits, then the neighbour check (pure; unit-tested). Blanks bad values in place and
    names them in qc_flags."""
    import statistics
    for r in rows:
        flags = []
        for k, (lo, hi) in DAILY_RANGE.items():
            v = r.get(k)
            if v is not None and not (lo <= v <= hi):
                r[k] = None
                flags.append(k)
        if r.get("tmax_c") is not None and r.get("tmin_c") is not None and r["tmax_c"] < r["tmin_c"]:
            r["tmax_c"] = r["tmin_c"] = None
            flags += ["tmax_c", "tmin_c"]
        r["qc_flags"] = flags
    pts = [r for r in rows if r.get("lat") is not None and r.get("lon") is not None and r.get("elev_m") is not None]

    def km(a, b):
        return math.hypot((a["lat"] - b["lat"]) * 111.0, (a["lon"] - b["lon"]) * 111.0 * math.cos(math.radians(b["lat"])))

    def temp_offset(r, k):
        nb = [x[k] for x in pts if x is not r and x.get(k) is not None and km(x, r) <= BUDDY_KM]
        return abs(r[k] - statistics.median(nb)) if r.get(k) is not None and len(nb) >= BUDDY_MIN else 0.0
    faults = [r for r in pts if temp_offset(r, "tmax_c") > TEMP_FAULT_C and temp_offset(r, "tmin_c") > TEMP_FAULT_C]
    for r in faults:  # decided on the unmodified values, then applied
        r["tmax_c"] = r["tmin_c"] = None
        r["qc_flags"] += ["tmax_c", "tmin_c"]
    for r in rows:
        r["qc_flags"] = ";".join(r.get("qc_flags", []))
    return rows


def collect(day, networks=NETWORKS + ("RAWS",)):
    """networks: which to fetch. RAWS first in a catch-up: FEMS drops data after 14 days, while IEM
    keeps its full archive and can be filled in any time."""
    rows, counts = [], {}
    import re  # any IEM network, e.g. OR_ASOS (2026-12-06: one state per run); the name goes into a URL, so validate it
    iem = [n for n in networks if n != "RAWS"]
    assert all(re.fullmatch(r"[A-Z]{2}_[A-Z0-9]+", n) for n in iem), iem
    for net in iem:
        got = iem_network(net, day)
        rows += got
        counts[net] = len(got)
        time.sleep(60)  # IEM rate-limits quick successive requests
    if "RAWS" in networks:
        try:
            got = fems_raws(day)
        except RuntimeError as e:
            # 2026-12-17: FEMS 504s threw away the day's IEM rows too (2 failed runs). Keep them; the archive merge
            # keeps the larger version per network, and the 3-days-ago re-fetch fills RAWS (FEMS keeps 14 days)
            print(f"::warning::RAWS (FEMS) unavailable for {day}, saved without it: {str(e)[:200]}")
            got = []
        rows += got
        counts["RAWS"] = len(got)
    qc_daily(rows)
    counts["values_blanked_by_qc"] = sum(len(r["qc_flags"].split(";")) for r in rows if r["qc_flags"])
    return rows, counts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=str(dt.date.today() - dt.timedelta(days=1)))
    ap.add_argument("--out", required=True)
    ap.add_argument("--networks", default=",".join(NETWORKS + ("RAWS",)),
                    help="comma list, e.g. RAWS, or another state's IEM networks: OR_ASOS,OR_RWIS,OR_DCP,OR_COOP (RAWS is California's list)")
    a = ap.parse_args()
    rows, counts = collect(a.date, tuple(a.networks.split(",")))
    with open(a.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c) for c in COLS})
    print(a.date, counts, "stations", sum(v for k, v in counts.items() if k != "values_blanked_by_qc"))


if __name__ == "__main__":
    main()
