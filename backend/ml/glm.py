"""GOES GLM lightning (D36, 2026-11-29). NOAA open data on S3 (no account): GLM-L2-LCFA, one netCDF per
20 s. West-coast coverage: GOES-17 2019-2022, GOES-18 2023+ (GOES-16 2018 covers California only
partly). Files are read in memory and reduced to flash counts per 0.25-degree cell; nothing raw is kept.

  python -m ml.glm test --out glm_sampling_test.json     # full vs 1-in-30 sampled counts on 3 days
"""
import argparse
import datetime as dt
import io
import json
import re
import time

import netCDF4
import numpy as np
import requests

CA = (32.0, 42.5, -125.0, -114.0)  # lat min, lat max, lon min, lon max
CELL = 0.25


def satellite(day):
    return "goes18" if day >= dt.date(2023, 1, 4) else "goes17" if day >= dt.date(2019, 2, 12) else "goes16"


def keys(day):
    """Every GLM file key for one UTC day (S3 listing with continuation)."""
    sat, doy = satellite(day), day.timetuple().tm_yday
    out, token = [], None
    for hour in range(24):
        token = None
        while True:
            params = {"list-type": 2, "prefix": f"GLM-L2-LCFA/{day.year}/{doy:03d}/{hour:02d}/"}
            if token:
                params["continuation-token"] = token
            for attempt in range(5):  # 2026-11-30: one listing ReadTimeout killed a worker; retry like downloads
                try:
                    r = requests.get(f"https://noaa-{sat}.s3.amazonaws.com/", params=params, timeout=60)
                    r.raise_for_status()
                    break
                except requests.RequestException:
                    if attempt == 4:
                        raise
                    time.sleep(10 * (attempt + 1))
            out += re.findall(r"<Key>([^<]+\.nc)</Key>", r.text)
            m = re.search(r"<NextContinuationToken>([^<]+)</NextContinuationToken>", r.text)
            if not m:
                break
            token = m.group(1)
    return sat, out


def flashes(sat, key):
    """(lat, lon) of every flash in one file inside California's box."""
    for attempt in range(4):
        try:
            r = requests.get(f"https://noaa-{sat}.s3.amazonaws.com/{key}", timeout=60)
            r.raise_for_status()
            break
        except requests.RequestException:
            time.sleep(5 * (attempt + 1))
    else:  # 2026-11-30: None, not "no flashes": a failed file is unknown, never zero lightning
        return None, None
    with netCDF4.Dataset("mem.nc", memory=r.content) as ds:
        la, lo = ds["flash_lat"][:].filled(np.nan), ds["flash_lon"][:].filled(np.nan)
    m = (la >= CA[0]) & (la <= CA[1]) & (lo >= CA[2]) & (lo <= CA[3])
    return la[m], lo[m]


def cell_counts(sat, ks):
    c = {}
    for k in ks:
        la, lo = flashes(sat, k)
        if la is None:  # failed file: skipped (research-only sampling comparison)
            continue
        for a, b in zip(np.floor(la / CELL) * CELL, np.floor(lo / CELL) * CELL):
            c[(round(float(a), 2), round(float(b), 2))] = c.get((round(float(a), 2), round(float(b), 2)), 0) + 1
    return c


def save_day(day, path, limit=None):
    """Every California flash of one UTC day with its file index (small: CA flashes only), so sampling
    rates and radii can be compared offline without downloading again."""
    sat, ks = keys(day)
    ks = ks[:limit] if limit else ks
    la_all, lo_all, fi_all = [], [], []
    for i, k in enumerate(ks):
        la, lo = flashes(sat, k)
        if la is None:
            continue
        la_all.append(la); lo_all.append(lo); fi_all.append(np.full(len(la), i))
    np.savez(path, lat=np.concatenate(la_all), lon=np.concatenate(lo_all), fidx=np.concatenate(fi_all), n_files=len(ks), sat=sat)


def backfill(data, out_dir, every=10, years=None, shard=None, dates_file=None):
    """D36 bulk: for every fire/control date in the training table, keep every `every`-th GLM file's
    California flashes (decided 2026-11-30: 1-in-10 matches full counts within 25 km of fires, 340 vs 359
    median on 2023-08-15). One small .npz per UTC day; resumable (existing days are skipped)."""
    import os
    import pandas as pd
    os.makedirs(out_dir, exist_ok=True)
    dates = sorted(pd.read_csv(data, usecols=["acq_date"])["acq_date"].unique())
    dates = [d for d in dates if d >= "2018-01-01" and (not years or d[:4] in years)]
    if dates_file:  # priority subset (e.g. the morning Red Flag evaluation's days), fetched before the rest
        wanted = {l.strip() for l in open(dates_file) if l.strip()}
        dates = [d for d in dates if d in wanted]
    missing = set()
    if os.path.exists(os.path.join(out_dir, "missing_days.txt")):
        missing = {l.split()[0] for l in open(os.path.join(out_dir, "missing_days.txt"))}
    todo = [d for d in dates if not os.path.exists(os.path.join(out_dir, f"glm_{d}.npz")) and d not in missing]
    if shard:  # "i/n": this worker takes every n-th day starting at i (6 workers ~ 2 days instead of ~13)
        i0, n = map(int, shard.split("/"))
        todo = todo[i0::n]
    print(f"{len(todo)} of {len(dates)} days to fetch (1 file in {every})", flush=True)
    for i, ds in enumerate(todo):
        day = dt.date.fromisoformat(ds)
        sat, ks = keys(day)
        if not ks:  # no archive for this day (GOES-16 GLM starts 2018-02-13): blank, never "zero lightning"
            with open(os.path.join(out_dir, "missing_days.txt"), "a") as fh:
                fh.write(f"{ds} {sat} no files in the public archive\n")
            continue
        ks = ks[::every]
        la_all, lo_all, fi_all, failed = [], [], [], 0
        for j, k in enumerate(ks):
            la, lo = flashes(sat, k)
            if la is None:
                failed += 1
                continue
            la_all.append(la); lo_all.append(lo); fi_all.append(np.full(len(la), j))
        tmp = os.path.join(out_dir, f".glm_{ds}.{os.getpid()}.npz")  # atomic: workers may overlap on a day
        np.savez(tmp, lat=np.concatenate(la_all) if la_all else np.empty(0),
                 lon=np.concatenate(lo_all) if lo_all else np.empty(0), fidx=np.concatenate(fi_all) if fi_all else np.empty(0),
                 n_files=len(ks), n_failed=failed, every=every, sat=sat)
        os.replace(tmp, os.path.join(out_dir, f"glm_{ds}.npz"))
        if i % 10 == 0:
            print(i, ds, sat, len(ks), "files", flush=True)


def lightning_event(rows, glm_dir, km=25.0):
    """D36 input: GLM flashes within `km` of each row's point on its UTC day, scaled by the sampling rate
    (a day kept 1 file in N counts N per flash). NaN where the day has no archive or was not fetched:
    blank, never zero. rows: DataFrame with lat, lon, acq_date."""
    import os
    from scipy.spatial import cKDTree
    out = np.full(len(rows), np.nan)
    lat, lon = rows["lat"].astype(float).values, rows["lon"].astype(float).values
    for ds, idx in rows.groupby("acq_date").indices.items():
        f = os.path.join(glm_dir, f"glm_{ds}.npz")
        if not os.path.exists(f):
            continue
        z = np.load(f)
        scale = int(z["every"]) if "every" in z.files else 1
        if "n_failed" in z.files and int(z["n_files"]) and int(z["n_failed"]) / int(z["n_files"]) > 0.10:
            continue  # >10 % of the day's files failed to download: unknown (blank), never a low count
        if len(z["lat"]) == 0:
            out[idx] = 0.0
            continue
        k = 111.0  # km per degree; longitude scaled by cos(lat) at California's latitude
        c = np.cos(np.radians(37.0))
        tree = cKDTree(np.c_[z["lat"] * k, z["lon"] * k * c])
        pts = np.c_[lat[idx] * k, lon[idx] * k * c]
        out[idx] = np.array([len(v) for v in tree.query_ball_point(pts, r=km)], float) * scale
    return out


def test(out):
    import os
    res = {}
    for ds in ("2023-08-15", "2021-11-01", "2020-08-16"):
        day = dt.date.fromisoformat(ds)
        path = os.path.join(os.path.dirname(out), f"glm_flashes_{ds}.npz")
        if not os.path.exists(path):
            save_day(day, path)
        z = np.load(path)
        f, n = z["fidx"], int(z["n_files"])
        def counts(sel):
            c = {}
            for a, b in zip(np.floor(z["lat"][sel] / CELL) * CELL, np.floor(z["lon"][sel] / CELL) * CELL):
                c[(round(float(a), 2), round(float(b), 2))] = c.get((round(float(a), 2), round(float(b), 2)), 0) + 1
            return c
        sat = str(z["sat"])
        ks = range(n)
        full = counts(np.ones(len(f), bool))
        samp = counts(f % 30 == 0)
        cells = sorted(set(full) | set(samp))
        f = np.array([full.get(c, 0) for c in cells], float)
        s = np.array([samp.get(c, 0) for c in cells], float) * 30
        lit_full, lit_samp = f > 0, s > 0
        res[ds] = {"satellite": sat, "files": n, "flashes CA (full)": int(f.sum()), "flashes CA (sampled x30)": int(s.sum()),
                   "cells with lightning (full)": int(lit_full.sum()), "of those also seen when sampled": int((lit_full & lit_samp).sum()),
                   "cells with >=10 flashes (full)": int((f >= 10).sum()),
                   "of those seen when sampled": int(((f >= 10) & lit_samp).sum()),
                   "log-count correlation": round(float(np.corrcoef(np.log1p(f), np.log1p(s))[0, 1]), 3) if len(cells) > 2 else None}
        print(ds, res[ds], flush=True)
    json.dump(res, open(out, "w"), indent=1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("test")
    t.add_argument("--out", required=True)
    b = sub.add_parser("backfill")
    b.add_argument("--data", required=True)
    b.add_argument("--out-dir", required=True)
    b.add_argument("--every", type=int, default=10)
    b.add_argument("--years", nargs="+", default=None)
    b.add_argument("--shard", default=None, help="i/n: take every n-th remaining day from i")
    b.add_argument("--dates-file", default=None, help="only these days (one YYYY-MM-DD per line)")
    a = ap.parse_args()
    if a.cmd == "test":
        test(a.out)
    else:
        backfill(a.data, a.out_dir, a.every, a.years, a.shard, a.dates_file)
