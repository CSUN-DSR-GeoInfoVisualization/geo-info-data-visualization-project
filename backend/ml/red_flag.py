"""B3: NWS Red Flag Warnings as a benchmark (never a model input: gate 3 leakage list).

IEM's VTEC archive answers "which warnings covered this point" for zone-based products such as
Red Flag Warnings (FW.W), 2006 onward (IEM zone archive; earlier rows stay blank). One request per 0.1-degree map tile covers every training
row snapped to that tile and the live tile itself.

  python -m ml.red_flag fetch --dir ~/firescope_backfill/rfw          (resumable, ~1 request/s)
  python -m ml.red_flag batch --dir ... --inp rows.csv --out x_rfw.csv  (bench_rfw per row)
"""
import argparse
import csv
import datetime as dt
import json
import os
import time
from zoneinfo import ZoneInfo

import requests

API = "https://mesonet.agron.iastate.edu/json/vtec_events_bypoint.py"
UA = {"User-Agent": "FireScope-research/1.0"}
START, PACIFIC = "2006-01-01", ZoneInfo("America/Los_Angeles")


def _tile(lat, lon):
    return f"{round(float(lat), 1):.1f},{round(float(lon), 1):.1f}"


def fetch(d, tiles=None, workers=3):
    """Per-point queries are correct across fire-zone redefinitions (IEM matches each warning
    to the zone polygon valid when issued); ~7 s each, so 3 in flight (~0.4/s, gentle on IEM)."""
    from concurrent.futures import ThreadPoolExecutor
    from ml.live_features import land_tiles
    os.makedirs(d, exist_ok=True)
    tiles = [t for t in (tiles or land_tiles()) if not os.path.exists(os.path.join(d, f"{_tile(*t)}.json"))]
    from ml import iem_gate
    if tiles and iem_gate.stopped():  # IEM stopped (2026-12-06): no other archive goes back to 2006; their bench_rfw stays blank
        print(f"!! IEM stopped: {len(tiles)} new tiles not fetched; their rows get no Red Flag record", flush=True)
        return
    end = str(dt.date.today() + dt.timedelta(days=1))
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for k, _ in enumerate(ex.map(lambda t: _fetch_one(d, t, end), tiles)):
            if k % 100 == 0:
                print(f"{k}/{len(tiles)} remaining tiles", flush=True)


def _fetch_one(d, tile, end):
    la, lo = tile
    path = os.path.join(d, f"{_tile(la, lo)}.json")
    if True:
        for attempt in range(5):
            try:
                r = requests.get(API, params={"lat": la, "lon": lo, "sdate": START, "edate": end}, headers=UA, timeout=120)
                r.raise_for_status()
                break
            except requests.RequestException:
                if attempt == 4:
                    raise
                time.sleep(15 * (attempt + 1))
        ev = [{"issue": e["issue"], "expire": e["expire"], "ugc": e.get("ugc")} for e in r.json().get("events", [])
              if e.get("phenomena") == "FW" and e.get("significance") == "W"]
        json.dump(ev, open(path, "w"))
        time.sleep(1.0)  # polite to a free academic service


def days_under_warning(events):
    """Set of Pacific dates any part of which a Red Flag Warning covered."""
    out = set()
    for e in events:
        a = dt.datetime.fromisoformat(e["issue"].replace("Z", "+00:00")).astimezone(PACIFIC).date()
        b = dt.datetime.fromisoformat(e["expire"].replace("Z", "+00:00")).astimezone(PACIFIC).date()
        if b < a:  # IEM reports expire < issue for some cancelled products; count the issue day only
            b = a
        for i in range((b - a).days + 1):
            out.add(str(a + dt.timedelta(days=i)))
    return out


def batch(d, inp, out):
    cache = {}
    with open(inp, newline="") as f:
        rows = list(csv.DictReader(f))
    n_hit = n_known = 0
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["lat", "lon", "acq_date", "fire", "bench_rfw"])
        w.writeheader()
        for r in rows:
            t = _tile(r["lat"], r["lon"])
            if t not in cache:
                p = os.path.join(d, f"{t}.json")
                cache[t] = days_under_warning(json.load(open(p))) if os.path.exists(p) else None
            days = cache[t]
            v = "" if days is None or r["acq_date"] < START else int(r["acq_date"] in days)
            if v != "":
                n_known += 1
                n_hit += v
            w.writerow({k: r[k] for k in ("lat", "lon", "acq_date", "fire")} | {"bench_rfw": v})
    print(f"{n_known} rows with a warning record, {n_hit} under a Red Flag Warning ({n_hit / max(n_known, 1):.1%})")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--dir", required=True)
    b = sub.add_parser("batch")
    b.add_argument("--dir", required=True)
    b.add_argument("--inp", required=True)
    b.add_argument("--out", required=True)
    a = ap.parse_args()
    fetch(a.dir) if a.cmd == "fetch" else batch(a.dir, a.inp, a.out)
