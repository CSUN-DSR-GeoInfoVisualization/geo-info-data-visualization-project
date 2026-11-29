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
COLS = ["date", "network", "station", "lat", "lon", "tmax_c", "tmin_c", "precip_mm", "rh_min", "rh_mean",
        "wind_max_ms", "gust_max_ms", "offshore_max_ms", "vpd_max_kpa", "n_obs"]
KT, MPH = 0.514444, 0.44704


def _get(url, params, tries=6):
    """GET with polite backoff: IEM answers 'Too many requests' when hit quickly."""
    for k in range(tries):
        try:
            r = requests.get(url, params=params, headers=UA, timeout=180)
            if r.status_code == 200 and "Too many requests" not in r.text[:200]:
                return r.text
        except requests.RequestException:
            pass
        time.sleep(30 * (k + 1))
    raise RuntimeError(f"{url} failed after {tries} tries")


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
        meta[f["properties"]["sid"]] = (round(la, 5), round(lo, 5))
    y, m, d = day.split("-")
    text = _get(IEM_DAILY, [("network", net), ("stations", "_ALL"), ("year1", y), ("month1", m), ("day1", d),
                            ("year2", y), ("month2", m), ("day2", d), ("na", "blank"), ("format", "csv")]
                + [("var", v) for v in ("max_temp_f", "min_temp_f", "precip_in", "min_rh", "avg_rh",
                                        "max_wind_speed_kts", "max_wind_gust_kts")])
    out = []
    for r in csv.DictReader(io.StringIO(text)):
        la, lo = meta.get(r["station"], (None, None))
        f2c = lambda x: None if _f(x) is None else round((_f(x) - 32) * 5 / 9, 2)
        row = {"date": day, "network": net, "station": r["station"], "lat": la, "lon": lo,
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
    by = {}
    for r in hourly_rows:
        by.setdefault(r["StationId"], []).append(r)
    out = []
    for sid, rows in by.items():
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
        out.append({"date": day, "network": "RAWS", "station": sid, "lat": None, "lon": None,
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
        rows += [r for r in csv.DictReader(io.StringIO(text)) if r.get("StationId")]
        time.sleep(2)
    out = raws_daily(rows, day)
    for r in out:
        r["lat"], r["lon"] = meta.get(str(r["station"]), (None, None))
    return out


def collect(day):
    rows, counts = [], {}
    for net in NETWORKS:
        got = iem_network(net, day)
        rows += got
        counts[net] = len(got)
        time.sleep(60)  # IEM rate-limits quick successive requests
    got = fems_raws(day)
    rows += got
    counts["RAWS"] = len(got)
    return rows, counts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=str(dt.date.today() - dt.timedelta(days=1)))
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    rows, counts = collect(a.date)
    with open(a.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c) for c in COLS})
    print(a.date, counts, "total", sum(counts.values()))


if __name__ == "__main__":
    main()
