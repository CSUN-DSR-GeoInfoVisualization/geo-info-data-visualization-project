"""GEFSv12 reforecast 00Z morning forecasts for 2001-2009 fire days (registry D.aw): the 06:00 test before HRRR exists.

Source: NOAA GEFSv12 reforecast on AWS open data (noaa-gefs-retrospective, 2000-2019, control member c00, 0.25 deg,
3-hourly), no key, not IEM. The 00Z run of the fire day (UTC) starts 16:00/17:00 Pacific the evening before, so it is
known by 06:00. Only the needed fields are fetched with byte ranges from the .idx files; data template 5.3, decoded by
ml.research.hrrr_grib.decode. RH from 2 m specific humidity, temperature and surface pressure. Output: the same
{cell: {local hour: (gust, speed, dir_from, rh, t_c)}} as ml.research.hrrr_morning.run, so its build() writes the same files,
to a SEPARATE cache (morning_cache_gefs). 3-hourly: fire-day hours between steps stay blank (morning_eval skips them).
  PYTHONPATH=. python -m ml.research.gefs_morning build --start 2001-01-01 --end 2009-12-31
"""
import datetime as dt
import math
import sys

from ml.research import hrrr_grib as G
from ml.research import hrrr_morning as H

URL = ("https://noaa-gefs-retrospective.s3.amazonaws.com/GEFSv12/reforecast/{y}/{d}00/c00/Days%3A1-10/"
       "{v}_{d}00_c00.grib2")
FILES = {"gust": ("gust_sfc", ":GUST:surface:"), "u": ("ugrd_hgt", ":UGRD:10 m above ground:"),
         "v": ("vgrd_hgt", ":VGRD:10 m above ground:"), "t": ("tmp_2m", ":TMP:2 m above ground:"),
         "q": ("spfh_2m", ":SPFH:2 m above ground:"), "p": ("pres_sfc", ":PRES:surface:")}
LEADS = range(3, 37, 3)
G.NY, G.NX = 721, 1440  # shortcut: decode() reads these globals; this module runs in its own research process


def _ij(lat, lon):  # global 0.25 deg grid, north to south, 0..359.75 east
    return round((90 - lat) / 0.25), round((lon % 360) / 0.25) % 1440


def _rh(t_k, q, p):
    e = q * p / (0.622 + 0.378 * q)  # vapour pressure, Pa
    es = 611.2 * math.exp(17.67 * (t_k - 273.15) / (t_k - 29.65))
    return max(0.0, min(100.0, 100.0 * e / es))


def _ranges(idx, pat):
    lines, out = idx.decode().strip().split("\n"), {}
    for k, ln in enumerate(lines):
        if pat in ln and " hour fcst" in ln:
            h = int(ln.split(":")[5].split()[0])
            if h in LEADS:
                out[h] = (int(ln.split(":")[1]), int(lines[k + 1].split(":")[1]) - 1 if k + 1 < len(lines) else "")
    return out


def _idx(url):
    """H._get with a back-off: 2026-12-09 ~23:00 a DNS outage outlasted its 4 instant retries and stopped the build."""
    import time
    for wait in (0, 15, 60, 180, 600):
        time.sleep(wait)
        try:
            return H._get(url)
        except H.requests.RequestException:
            pass
    raise RuntimeError(f"{url}: still unreachable after ~14 min of retries")


def run(day, cells, vars=None):
    """ml.research.hrrr_morning.run's output from the GEFSv12 00Z control run of `day`; None if the run is missing."""
    pos = {c: _ij(*c) for c in cells}
    t0 = dt.datetime.combine(day, dt.time(0), dt.timezone.utc)
    d = day.strftime("%Y%m%d")
    grids = {}
    for k, (v, pat) in FILES.items():
        url = URL.format(y=day.year, d=d, v=v)
        idx = _idx(url + ".idx")
        if idx is None:
            return None
        for h, (a, b) in _ranges(idx, pat).items():
            for tries in range(4):  # AWS read timeouts happen; then that step stays blank
                try:
                    r = H.S.get(url, headers={"Range": f"bytes={a}-{b}"}, timeout=120)
                    r.raise_for_status()
                    g = G.decode(r.content)
                    grids.setdefault(h, {})[k] = {c: float(g[i, j]) for c, (i, j) in pos.items()}
                    break
                except H.requests.RequestException:
                    pass
    out = {c: {} for c in cells}
    for h, g in grids.items():
        if set(g) != set(FILES):
            continue
        when = (t0 + dt.timedelta(hours=h)).astimezone(H.LA).strftime("%Y-%m-%dT%H:00")
        for c in cells:
            u, v_, tk = g["u"][c], g["v"][c], g["t"][c]
            out[c][when] = (round(g["gust"][c], 2), round(math.hypot(u, v_), 2),
                            round(math.degrees(math.atan2(-u, -v_)) % 360, 2), round(_rh(tk, g["q"][c], g["p"][c]), 2),
                            round(tk - 273.15, 2))
    return out if grids else None


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("cmd", choices=["build", "one"])
    p.add_argument("--start", required=True)
    p.add_argument("--end", required=True)
    p.add_argument("--cache", default="/home/cohedo/firescope_backfill/morning_cache_gefs")
    p.add_argument("--data", default="/home/cohedo/firescope_backfill/merged_v38.csv")
    a = p.parse_args()
    if a.cmd == "one":  # self-check: one run at three cells, values in physical ranges
        r = run(dt.date.fromisoformat(a.start), [(38.5, -122.5), (34.25, -118.25), (40.75, -121.0)])
        for c, hrs in r.items():
            print(c, len(hrs), list(hrs.items())[:3])
            for gust, sp, dr, rh, tc in hrs.values():
                assert 0 <= gust < 60 and 0 <= sp < 60 and 0 <= dr < 360 and 0 <= rh <= 100 and -40 < tc < 55
        sys.exit()
    H.run = run  # build() writes the same file shape from these runs
    H.build(a.data, a.cache, dt.date.fromisoformat(a.start), dt.date.fromisoformat(a.end), workers=3)
