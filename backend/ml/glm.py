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
            r = requests.get(f"https://noaa-{sat}.s3.amazonaws.com/", params=params, timeout=60)
            r.raise_for_status()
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
    else:
        return np.empty(0), np.empty(0)
    with netCDF4.Dataset("mem.nc", memory=r.content) as ds:
        la, lo = ds["flash_lat"][:].filled(np.nan), ds["flash_lon"][:].filled(np.nan)
    m = (la >= CA[0]) & (la <= CA[1]) & (lo >= CA[2]) & (lo <= CA[3])
    return la[m], lo[m]


def cell_counts(sat, ks):
    c = {}
    for k in ks:
        la, lo = flashes(sat, k)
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
        la_all.append(la); lo_all.append(lo); fi_all.append(np.full(len(la), i))
    np.savez(path, lat=np.concatenate(la_all), lon=np.concatenate(lo_all), fidx=np.concatenate(fi_all), n_files=len(ks), sat=sat)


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
    a = ap.parse_args()
    test(a.out)
