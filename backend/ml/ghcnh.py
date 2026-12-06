"""NOAA GHCN-hourly (GHCNh) as the fallback for IEM's ASOS archive (2026-12-06; IEM unreachable from this machine).

Same airport observations (METAR routine FM-15 + special FM-16, IEM report_type 3 + 4), from NOAA directly, about 4 days
behind real time. rows() returns them in IEM's onlycomma shape (valid in Pacific time, tmpf, relh, sknt, drct, gust,
p01i), so ml.station_truth.daily() and its QC apply unchanged. One small parquet file per station-year.

  python -m ml.ghcnh check SFO 2026-11-01 2026-11-28 --truth stations/asos_daily_v2.csv   (vs stored IEM days)
"""
import datetime as dt
import io
import os
import time

import pandas as pd
import requests

BASE = "https://www.ncei.noaa.gov/oa/global-historical-climatology-network/hourly"
LIST = f"{BASE}/doc/ghcnh-station-list.csv"
YEAR = BASE + "/access/by-year/{y}/parquet/GHCNh_{gid}_{y}.parquet"
CACHE = os.path.expanduser("~/firescope_backfill/stations/ghcnh_station_list.csv")
UA = {"User-Agent": "FireScope-research/1.0"}
_IDS = {}


def _get(url):
    for a in range(3):
        try:
            r = requests.get(url, headers=UA, timeout=180)
            if r.status_code == 404:
                return None
            r.raise_for_status()
            return r.content
        except requests.RequestException:
            if a == 2:
                raise
            time.sleep(20 * (a + 1))


def ghcn_id(sid):
    """IEM ASOS id (e.g. SFO, L08) -> GHCNh id via the ICAO code K<sid>; None if NOAA lists no such station."""
    if not _IDS:
        if not os.path.exists(CACHE) or time.time() - os.path.getmtime(CACHE) > 7 * 86400:
            open(CACHE, "wb").write(_get(LIST))
        g = pd.read_csv(CACHE, dtype=str)
        g = g[g["ICAO"].notna()].assign(pref=lambda x: x["GHCN_ID"].str[:3].map({"USW": 0, "USI": 1}).fillna(2))
        _IDS.update(g.sort_values("pref").drop_duplicates("ICAO").set_index("ICAO")["GHCN_ID"].to_dict())
    return _IDS.get("K" + sid)


def rows(sid, year, since=None):
    """IEM-shaped hourly dicts for one station from `since` (a date) to the end of `year`; [] if NOAA has none."""
    gid = ghcn_id(sid)
    raw = _get(YEAR.format(y=year, gid=gid)) if gid else None
    if not raw:
        return []
    d = pd.read_parquet(io.BytesIO(raw))
    d = d[d["temperature_Report_Type"].isin(["FM15", "FM16"]) | d["wind_speed_Report_Type"].isin(["FM15", "FM16"])]
    t = pd.to_datetime(d["DATE"], utc=True).dt.tz_convert("America/Los_Angeles")
    keep = t.dt.date >= (since or dt.date(year, 1, 1))
    d, t = d[keep], t[keep]
    num = lambda c: pd.to_numeric(d[c], errors="coerce")
    out = pd.DataFrame({"valid": t.dt.strftime("%Y-%m-%d %H:%M"),
                        "tmpf": num("temperature") * 1.8 + 32, "relh": num("relative_humidity"),
                        "sknt": num("wind_speed") / 0.5144, "drct": num("wind_direction"),
                        "gust": num("wind_gust") / 0.5144, "p01i": num("precipitation") / 25.4})
    out = out.sort_values("valid").round(4).astype(object).where(out.notna(), "")
    return [{k: ("" if v == "" else str(v)) for k, v in r.items()} for r in out.to_dict("records")]


def complete_days(hourly):
    """Dates with temperature and wind in >= 23 of 24 local hours. NOAA's copy sometimes misses part of a day (SFO
    2026-11-09: 20 reports vs IEM's 45, missing the windiest hours) yet passes the 18-report rule, so the fallback
    keeps only complete days and leaves the rest empty for IEM to fill when it is back."""
    hrs = {}
    for r in hourly:
        if r["tmpf"] != "" and r["sknt"] != "":
            hrs.setdefault(r["valid"][:10], set()).add(r["valid"][11:13])
    return {d for d, h in hrs.items() if len(h) >= 23}


if __name__ == "__main__":
    import argparse
    from ml.station_truth import daily
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["check"]); ap.add_argument("sid", help="comma list"); ap.add_argument("start"); ap.add_argument("end")
    ap.add_argument("--truth", required=True)
    a = ap.parse_args()
    s, e = dt.date.fromisoformat(a.start), dt.date.fromisoformat(a.end)
    h = rows(a.sid, s.year, s)
    ok = complete_days(h)
    got = {d: r for d, r in daily(h).items() if d in ok}
    iem = pd.read_csv(a.truth, dtype=str, keep_default_na=False)
    iem = iem[(iem.station == a.sid) & (iem.date >= a.start) & (iem.date <= a.end)].set_index("date")
    for c in ("temperature_celsius", "humidity", "wind_speed", "gust_max", "rh_min", "precip_mm"):
        p = [(float(got[d][c]), float(iem.loc[d, c])) for d in iem.index if d in got and got[d][c] != "" and iem.loc[d, c] != ""]
        diff = [abs(x - y) for x, y in p]
        print(f"{a.sid} {c:20s} days {len(p):3d}  mean |diff| {sum(diff) / max(len(diff), 1):.3f}  max {max(diff, default=0):.2f}")
