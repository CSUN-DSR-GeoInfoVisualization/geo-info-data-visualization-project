"""Per-day History layers for the Play years view (owner 2026-12-03). Static files in the website
(frontend/public/history-data/, served by Netlify's CDN; owner: the data lives in the main repo and grows daily,
and data commits never redeploy the API, whose Render root is backend/).

  tiles.json:              the 0.1-degree FireScope tile list; every file below indexes tiles in this order.
  weather/meta.json:       per variable: label, unit, display range [lo, hi], levels.
  weather/<var>_<year>.png gridMET daily weather/fuel (2000 onward): 8-bit grayscale, row = day of year (row 0 = Jan 1),
                           column = tile; 0 = no data, 1..LEVELS = lo..hi. PNG's row filter stores each day as its change
                           from the day before, so a variable-year is ~0.3 MB.
  redflag/<year>.json:     NWS Red Flag Warnings per tile and day (IEM VTEC archive, 2006 onward; a tile counts on every
                           Pacific calendar day a warning covering it was in effect).

Build: python -m data.history_layers --rfw ~/firescope_backfill/rfw --gridmet ~/firescope_backfill/gridmet_daily
"""
import argparse
import datetime as dt
import glob
import json
import os
from zoneinfo import ZoneInfo

DIR = os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "public", "history-data")
LEVELS = 32
PACIFIC = ZoneInfo("America/Los_Angeles")
# gridMET variable -> (label, unit, display range lo, hi). Ranges cover California's real spread; values outside clip.
GRIDMET = {"tmmx": ("Max temperature", "°F", -10, 120), "rmin": ("Min humidity", "%", 0, 100), "vs": ("Wind speed", "mph", 0, 45),
           "pr": ("Rain", "in", 0, 3), "vpd": ("Drying power (VPD)", "kPa", 0, 8), "fm100": ("100-hour fuel moisture", "%", 0, 35),
           "fm1000": ("1000-hour fuel moisture", "%", 0, 35), "erc": ("Energy Release Component", "", 0, 120), "bi": ("Burning Index", "", 0, 200)}
CONVERT = {"tmmx": lambda k: (k - 273.15) * 9 / 5 + 32, "vs": lambda v: v * 2.23694, "pr": lambda mm: mm / 25.4}


def tiles():
    t = json.load(open(os.path.join(os.path.dirname(__file__), "..", "ml", "models", "tile_fuel_v1.json")))
    return sorted(t.get("tiles", t))


def _write(name, obj):
    path = os.path.join(DIR, f"{name}.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w") as g:
        json.dump(obj, g, separators=(",", ":"))
    os.replace(path + ".tmp", path)


def build_redflag(rfw_dir):
    tl = tiles(); idx = {t: i for i, t in enumerate(tl)}
    per_year = {}
    for f in glob.glob(os.path.join(rfw_dir, "*.json")):
        t = os.path.basename(f)[:-5]
        if t not in idx:
            continue
        for ev in json.load(open(f)) or []:
            try:
                a = dt.datetime.fromisoformat(ev["issue"].replace("Z", "+00:00")).astimezone(PACIFIC).date()
                b = dt.datetime.fromisoformat(ev["expire"].replace("Z", "+00:00")).astimezone(PACIFIC).date()
            except (KeyError, ValueError, AttributeError):
                continue
            b = max(a, b)  # IEM lists expire < issue for some cancelled products: count the issue day only
            d = a
            while d <= b:
                per_year.setdefault(d.year, {}).setdefault(d.isoformat(), set()).add(idx[t])
                d += dt.timedelta(days=1)
    for y, days in sorted(per_year.items()):
        _write(f"redflag/{y}", {"layer": "redflag", "year": y, "days": {d: sorted(v) for d, v in sorted(days.items())}})
        print("redflag", y, "days with a warning", len(days), flush=True)


def build_gridmet(gm_dir):
    import numpy as np
    import pandas as pd
    from PIL import Image
    tl = tiles()
    _write("tiles", tl)
    _write("weather/meta", {"levels": LEVELS, "vars": {v: {"label": a, "unit": u, "range": [lo, hi]} for v, (a, u, lo, hi) in GRIDMET.items()}})
    by_year = {}
    for f in sorted(glob.glob(os.path.join(gm_dir, "????-??.csv"))):
        by_year.setdefault(int(os.path.basename(f)[:4]), []).append(f)
    os.makedirs(os.path.join(DIR, "weather"), exist_ok=True)
    for y, files in sorted(by_year.items()):
        m = pd.concat([pd.read_csv(f).set_index("tile") for f in files], axis=1).reindex(tl)
        n_days = (dt.date(y, 12, 31) - dt.date(y, 1, 1)).days + 1
        for var, (label, unit, lo, hi) in GRIDMET.items():
            img = np.zeros((n_days, len(tl)), dtype=np.uint8)
            last = -1
            for c in (c for c in m.columns if c.startswith(var + "_")):
                d = c.split("_")[1]; row = (dt.date(int(d[:4]), int(d[4:6]), int(d[6:])) - dt.date(y, 1, 1)).days
                v = CONVERT.get(var, lambda x: x)(pd.to_numeric(m[c], errors="coerce").astype(float))
                img[row] = (1 + ((v.clip(lo, hi) - lo) / (hi - lo) * (LEVELS - 1)).round()).fillna(0).astype(np.uint8).values
                last = max(last, row)
            if last < 0:
                continue
            out = os.path.join(DIR, "weather", f"{var}_{y}.png")
            Image.fromarray(img[: last + 1], mode="L").save(out + ".tmp.png", optimize=True)  # rows only up to the latest day
            os.replace(out + ".tmp.png", out)
        print("gridmet", y, "months", len(files), flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--rfw"); ap.add_argument("--gridmet")
    a = ap.parse_args()
    if a.rfw:
        build_redflag(a.rfw)
    if a.gridmet:
        build_gridmet(a.gridmet)
