"""Per-day History layers for the Play years view (owner 2026-12-03), one gzip file per layer and year in
data/history_layers/, served by /api/history/layer. Every file shares the 0.1-degree FireScope tile list.

  redflag_<year>: NWS Red Flag Warnings per tile and day (IEM VTEC archive, 2006 onward; a tile counts on every
                  Pacific calendar day a warning covering it was in effect).
  <var>_<year>:   gridMET daily weather/fuel per tile and day (2000 onward), quantised to one byte per tile-day
                  (0 = no data); "scale" maps it back: value = lo + (code - 1) * (hi - lo) / 254.

Build: python -m data.history_layers --rfw ~/firescope_backfill/rfw --gridmet ~/firescope_backfill/gridmet_daily
"""
import argparse
import datetime as dt
import glob
import gzip
import json
import os
from zoneinfo import ZoneInfo

DIR = os.path.join(os.path.dirname(__file__), "history_layers")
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
    os.makedirs(DIR, exist_ok=True)
    with gzip.open(os.path.join(DIR, f"{name}.json.gz"), "wb", compresslevel=9) as g:
        g.write(json.dumps(obj, separators=(",", ":")).encode())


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
        _write(f"redflag_{y}", {"layer": "redflag", "year": y, "tiles": tl, "days": {d: sorted(v) for d, v in sorted(days.items())}})
        print("redflag", y, "days with a warning", len(days), flush=True)


def build_gridmet(gm_dir):
    import pandas as pd
    tl = tiles()
    by_year = {}
    for f in sorted(glob.glob(os.path.join(gm_dir, "????-??.csv"))):
        by_year.setdefault(int(os.path.basename(f)[:4]), []).append(f)
    for y, files in sorted(by_year.items()):
        m = pd.concat([pd.read_csv(f).set_index("tile") for f in files], axis=1).reindex(tl)
        for var, (label, unit, lo, hi) in GRIDMET.items():
            cols = sorted(c for c in m.columns if c.startswith(var + "_"))
            if not cols:
                continue
            days = {}
            for c in cols:
                v = pd.to_numeric(m[c], errors="coerce").astype(float)
                v = CONVERT.get(var, lambda x: x)(v)
                code = (1 + ((v.clip(lo, hi) - lo) / (hi - lo) * 254).round()).fillna(0).astype(int)
                d = c.split("_")[1]
                days[f"{d[:4]}-{d[4:6]}-{d[6:]}"] = "".join(f"{x:02x}" for x in code)  # hex, 2 chars per tile
            _write(f"{var}_{y}", {"layer": var, "label": label, "unit": unit, "year": y, "scale": [lo, hi], "tiles": tl, "days": days})
        print("gridmet", y, "months", len(files), flush=True)


def load(name):
    f = os.path.join(DIR, f"{name}.json.gz")
    return open(f, "rb").read() if os.path.exists(f) else None


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--rfw"); ap.add_argument("--gridmet")
    a = ap.parse_args()
    if a.rfw:
        build_redflag(a.rfw)
    if a.gridmet:
        build_gridmet(a.gridmet)
