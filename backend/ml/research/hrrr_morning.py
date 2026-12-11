"""NOAA HRRR morning-forecast cache for the 06:00 Red Flag test (registry D.z, pre-registered 2026-12-06).

Source: NOAA HRRR on AWS open data (hrrrzarr, Zarr per variable, archive from 2018-07-13), no key, not IEM.
Known before 06:00 Pacific: the 06Z run (issued 22-23 h Pacific the evening before, published about 1 h later).
  day-before hours <- the day before's 06Z run (leads 1-25 h)
  fire-day hours   <- the fire day's 06Z run (leads 1-25 h), written to the plain AND the *_previous_day1 keys: the
                      key name is the evaluator's; here it means "latest run before 06:00", not "issued 24 h earlier".
Files have ml.research.morning_eval's cache shape (48 local hours, m/s, deg C, %), so ml.research.v4_morning scores them unchanged.
Winds are rotated from grid to earth axes (Lambert cone), as wgrib2 -new_grid_winds earth.

  PYTHONPATH=. python -m ml.research.hrrr_morning build --data $B/merged_v38.csv --cache $B/morning_cache_h06
  PYTHONPATH=. python -m ml.research.hrrr_morning check --cache $B/morning_cache_h06 --vs $B/morning_cache_hrrr
"""
import argparse
import datetime as dt
import json
import math
import os
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo

import numcodecs
import numpy as np
import pandas as pd
import requests
from pyproj import Proj

from ml.research.morning_eval import _key

ROOT = "https://hrrrzarr.s3.amazonaws.com/sfc/{d}/{d}_06z_fcst.zarr"
FIRST = dt.date(2018, 7, 14)  # first fire day whose day before has a 06Z run in the archive
LA = ZoneInfo("America/Los_Angeles")
LCC = Proj("+proj=lcc +lat_0=38.5 +lon_0=-97.5 +lat_1=38.5 +lat_2=38.5 +R=6371229")
X0, Y0, DX, CH = -2697520.14252193, -1587306.15255666, 3000.0, 150  # grid origin (Zarr coordinates), spacing, chunk
CONE = math.sin(math.radians(38.5))
VARS = {"gust": "surface/GUST", "u": "10m_above_ground/UGRD", "v": "10m_above_ground/VGRD",
        "rh": "2m_above_ground/RH", "t": "2m_above_ground/TMP"}
BLOSC = numcodecs.Blosc()
S = requests.Session()


def ij(lat, lon):
    x, y = LCC(lon, lat)
    return int(round((y - Y0) / DX)), int(round((x - X0) / DX))


def _get(url):
    for a in range(4):
        try:
            r = S.get(url, timeout=120)
            if r.status_code in (403, 404):
                return None
            r.raise_for_status()
            return r.content
        except requests.RequestException:
            if a == 3:
                raise


def run(day, cells, vars=VARS):
    """{cell: {local 'YYYY-MM-DDTHH:00': (gust, speed, dir_from, rh, t_c)}} from the 06Z run of `day`; None if missing.
    Other `vars` (no winds to rotate): the raw values in `vars` order."""
    base = ROOT.format(d=day.strftime("%Y%m%d"))
    metas = {k: _get(f"{base}/{g}/{g}/.zarray") for k, g in vars.items()}
    if any(m is None for m in metas.values()):
        return None
    metas = {k: json.loads(m) for k, m in metas.items()}  # dtype and fill differ by archive year (f2 2018, f4 2024)
    nt = next(iter(metas.values()))["shape"][0]
    fp = next(iter(vars.values()))
    lead = _get(f"{base}/{fp}/forecast_period/0")
    if lead is None:
        return None
    lead = np.frombuffer(BLOSC.decode(lead), "<i8")
    pos = {c: ij(*c) for c in cells}
    chunks = sorted({(i // CH, j // CH) for i, j in pos.values()})
    jobs = [(k, cy, cx) for k in vars for cy, cx in chunks]

    def fetch(job):
        k, cy, cx = job
        raw = _get(f"{base}/{vars[k]}/{vars[k]}/0.{cy}.{cx}")
        m = metas[k]
        if raw is None:  # Zarr leaves out an all-fill chunk: blank, as the format defines
            return job, np.full([nt, CH, CH], np.nan)
        a = np.frombuffer(BLOSC.decode(raw), m["dtype"]).astype(float).reshape(m["chunks"])[:nt]
        a[a == m["fill_value"]] = np.nan
        return job, a
    with ThreadPoolExecutor(6) as ex:
        arr = dict(ex.map(fetch, jobs))
    t0 = dt.datetime.combine(day, dt.time(6), dt.timezone.utc)
    when = [(t0 + dt.timedelta(hours=int(h))).astimezone(LA).strftime("%Y-%m-%dT%H:00") for h in lead[:nt]]
    out = {}
    for c, (i, j) in pos.items():
        g = {k: arr[(k, i // CH, j // CH)][:, i % CH, j % CH] for k in vars}
        if "u" not in g:
            out[c] = {w: tuple(None if np.isnan(g[k][n]) else round(float(g[k][n]), 4) for k in vars) for n, w in enumerate(when) if 1 <= lead[n] <= 25}
            continue
        a = math.radians(CONE * (c[1] + 97.5))
        ue, ve = math.cos(a) * g["u"] + math.sin(a) * g["v"], -math.sin(a) * g["u"] + math.cos(a) * g["v"]
        sp, dr = np.hypot(ue, ve), np.degrees(np.arctan2(-ue, -ve)) % 360
        out[c] = {w: tuple(None if np.isnan(x) else round(float(x), 2) for x in (g["gust"][n], sp[n], dr[n], g["rh"][n], g["t"][n] - 273.15))
                  for n, w in enumerate(when) if 1 <= lead[n] <= 25}
    return out


def write(cache, c, fire_day, before, fire):
    """One morning_eval-shaped file: 48 local hours, day before from `before`, fire day from `fire`."""
    names = ("wind_gusts_10m", "wind_speed_10m", "wind_direction_10m", "relative_humidity_2m", "temperature_2m")
    prev = fire_day - dt.timedelta(days=1)
    times = [f"{d}T{h:02d}:00" for d in (prev, fire_day) for h in range(24)]
    h = {"time": times}
    for n, name in enumerate(names):
        h[name] = [(before if t[:10] == str(prev) else fire).get(t, (None,) * 5)[n] for t in times]
        h[name + "_previous_day1"] = [fire.get(t, (None,) * 5)[n] if t[:10] == str(fire_day) else None for t in times]
    json.dump({"source": "NOAA HRRR 06Z (hrrrzarr), ml/research/hrrr_morning", "hourly": h}, open(os.path.join(cache, _key(c, str(fire_day)) + ".json"), "w"))


def build(data, cache, start, end, workers=4):
    from ml import live_features as L
    os.makedirs(cache, exist_ok=True)
    d = pd.read_csv(data, low_memory=False, usecols=["lat", "lon", "acq_date"])
    d = d[(d.acq_date.str[:10] >= str(start)) & (d.acq_date.str[:10] <= str(end))]
    need = {}  # fire day -> cells still without a file
    for la, lo, ds in zip(d.lat, d.lon, d.acq_date.str[:10]):
        c = L.cell_of(la, lo)
        if not os.path.exists(os.path.join(cache, _key(c, ds) + ".json")):
            need.setdefault(dt.date.fromisoformat(ds), set()).add(c)
    days = sorted(need)
    print(f"{sum(map(len, need.values()))} cell-days on {len(days)} fire days to build", flush=True)
    runs, missing, done = {}, 0, 0
    for b0 in range(0, len(days), 40):  # batches of fire days; each needs its own run and the day before's
        batch = days[b0:b0 + 40]
        want = {}
        for f in batch:
            for r in (f - dt.timedelta(days=1), f):
                want.setdefault(r, set()).update(need[f])
        todo = [r for r in want if r not in runs or not want[r] <= set(runs[r] or want[r])]
        with ThreadPoolExecutor(workers) as ex:
            for r, res in zip(todo, ex.map(lambda r: run(r, want[r]), todo)):
                runs[r] = res
        for f in batch:
            b, fr = runs.get(f - dt.timedelta(days=1)), runs.get(f)
            if b is None or fr is None:
                missing += len(need[f])
                continue
            for c in need[f]:
                write(cache, c, f, b[c], fr[c])
                done += 1
        runs = {r: v for r, v in runs.items() if r >= batch[-1] - dt.timedelta(days=1)}  # keep only what the next batch can reuse
        print(f"{dt.datetime.now(LA):%H:%M} through {batch[-1]}: {done} written, {missing} without a run", flush=True)


def add_ltng(cache, workers=4):
    """Add the fire day's hourly HRRR lightning threat (LTNG, entire atmosphere; same 06Z run as the fire-day hours) to
    every cache file as hourly["lightning_threat"] (fire-day hours; None on the day before). Adds a key, removes nothing."""
    by_day = {}
    for f in os.listdir(cache):
        h = json.load(open(os.path.join(cache, f)))["hourly"]
        if "lightning_threat" not in h:
            la, lo, ds = f[:-5].split("_")
            by_day.setdefault(dt.date.fromisoformat(ds), []).append((float(la), float(lo)))
    days = sorted(by_day)
    print(f"{sum(map(len, by_day.values()))} files on {len(days)} fire days", flush=True)
    for b0 in range(0, len(days), 40):
        batch = days[b0:b0 + 40]
        with ThreadPoolExecutor(workers) as ex:
            res = list(ex.map(lambda d: run(d, set(by_day[d]), {"ltng": "entire_atmosphere/LTNG"}), batch))
        for d, r in zip(batch, res):
            for c in by_day[d]:
                p = os.path.join(cache, _key(c, str(d)) + ".json")
                js = json.load(open(p))
                js["hourly"]["lightning_threat"] = [(r[c].get(t, (None,))[0] if r else None) if t[:10] == str(d) else None for t in js["hourly"]["time"]]
                json.dump(js, open(p, "w"))
        print(f"{dt.datetime.now(LA):%H:%M} through {batch[-1]}", flush=True)


def ltng_grid(data, out, start, end, workers=4):
    """Per fire day: {"lat_lon": max HRRR lightning threat over the fire day's local hours} for every land cell (the
    0.25-degree cells holding any `data` row), same 06Z run as the cache. For dev.35's forecast-outbreak share."""
    from ml import live_features as L
    os.makedirs(out, exist_ok=True)
    d = pd.read_csv(data, low_memory=False, usecols=["lat", "lon", "acq_date"])
    cells = sorted({L.cell_of(a, b) for a, b in zip(d.lat, d.lon)})
    days = sorted({dt.date.fromisoformat(x) for x in d.acq_date.str[:10] if str(start) <= x <= str(end)})
    days = [x for x in days if not os.path.exists(os.path.join(out, f"{x}.json"))]
    print(f"{len(cells)} land cells, {len(days)} fire days", flush=True)
    for b0 in range(0, len(days), 40):
        batch = days[b0:b0 + 40]
        with ThreadPoolExecutor(workers) as ex:
            res = list(ex.map(lambda x: run(x, set(cells), {"ltng": "entire_atmosphere/LTNG"}), batch))
        for x, r in zip(batch, res):
            if r is None:
                continue
            g = {f"{c[0]:.2f}_{c[1]:.2f}": max([v[0] for t, v in r[c].items() if t[:10] == str(x) and v[0] is not None], default=None)
                 for c in cells}
            json.dump(g, open(os.path.join(out, f"{x}.json"), "w"))
        print(f"{dt.datetime.now(LA):%H:%M} through {batch[-1]}", flush=True)


def check(cache, vs):
    """Day-before hours vs another cache's plain (near-analysis) values on shared files: are units, grid and wind
    rotation right? Expect high correlation and a small direction difference; a wrong rotation shows as a ~14 deg bias."""
    shared = sorted(set(os.listdir(cache)) & set(os.listdir(vs)))[:400]
    assert shared, "no shared files"
    pairs = {k: [] for k in ("wind_gusts_10m", "wind_speed_10m", "wind_direction_10m", "relative_humidity_2m", "temperature_2m")}
    for f in shared:
        a, b = json.load(open(os.path.join(cache, f)))["hourly"], json.load(open(os.path.join(vs, f)))["hourly"]
        for k in pairs:
            for t, x in zip(a["time"][:24], a[k][:24]):
                y = b[k][b["time"].index(t)] if t in b["time"] else None
                if x is not None and y is not None:
                    pairs[k].append((x, y))
    for k, p in pairs.items():
        x, y = np.array(p).T
        if k == "wind_direction_10m":
            dd = (x - y + 180) % 360 - 180
            m = np.array([s for s, _ in pairs["wind_speed_10m"]]) > 3  # direction only means something with wind
            print(f"{k:22s} n={m.sum():6d} median diff {np.median(dd[m]):+.1f} deg, median |diff| {np.median(np.abs(dd[m])):.1f} deg")
        else:
            print(f"{k:22s} n={len(x):6d} r={np.corrcoef(x, y)[0, 1]:.3f} mean {x.mean():.2f} vs {y.mean():.2f}")


if __name__ == "__main__":
    lat, lon = 21.138123, -122.719528  # the grid's first point must land on index (0, 0)
    assert ij(lat, lon) == (0, 0), ij(lat, lon)
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["build", "check", "ltng", "ltng_grid"])
    ap.add_argument("--data"); ap.add_argument("--cache", required=True); ap.add_argument("--vs")
    ap.add_argument("--start", default=str(FIRST)); ap.add_argument("--end", default="2025-12-31")
    a = ap.parse_args()
    if a.cmd == "build":
        build(a.data, a.cache, max(dt.date.fromisoformat(a.start), FIRST), dt.date.fromisoformat(a.end))
    elif a.cmd == "ltng_grid":
        ltng_grid(a.data, a.cache, max(dt.date.fromisoformat(a.start), FIRST), dt.date.fromisoformat(a.end))
    elif a.cmd == "ltng":
        add_ltng(a.cache)
    else:
        check(a.cache, a.vs)
