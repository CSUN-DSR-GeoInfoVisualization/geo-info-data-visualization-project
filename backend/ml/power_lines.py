"""B2 power lines (v3.6): distance from each row to the nearest power line, two independent
transmission sources plus OpenStreetMap distribution lines.

  cec_tline_m    California Energy Commission, California Electric Transmission Lines (state)
  hifld_tline_m  DHS HIFLD Electric Power Transmission Lines (federal; HIFLD Open closed
                 2025-08-26, layer still served; frozen copy DataLumos DOI 10.3886/E240591V1)
  osm_line_m     OpenStreetMap power=line (towered lines)
  osm_minor_m    OpenStreetMap power=minor_line|cable (distribution; single source, so blank
                 in training until a second distribution source exists)

Lines are a static snapshot (2024-2025): a fire does not create a power line, so the same
rule as roads applies (gate 3b). Distances use the densified line vertices (one per 100 m,
error < 50 m) in a haversine BallTree; capped at 20 km.

  python -m ml.power_lines fetch --dir ~/firescope_backfill/power
  python -m ml.power_lines batch --dir ... --inp rows.csv --out x_power.csv
"""
import argparse
import csv
import json
import math
import os
import time

import numpy as np
import requests

CA_BBOX = (-124.5, 32.5, -114.0, 42.1)
ARCGIS = {
    "cec": "https://services3.arcgis.com/bWPjFyq029ChCGur/arcgis/rest/services/Transmission_Line/FeatureServer/2",
    "hifld": "https://services1.arcgis.com/Hp6G80Pky0om7QvQ/arcgis/rest/services/Electric_Power_Transmission_Lines/FeatureServer/0",
}
# public Overpass instances (wiki.openstreetmap.org/wiki/Overpass_API#Public_Overpass_API_instances);
# rotated on 5xx/429 because one instance being overloaded is common (2026-11-28: 502 x4)
OVERPASS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter",
            "https://overpass.private.coffee/api/interpreter"]
CAP_M = 20000
STEP_M = 100
COLS = {"cec": "cec_tline_m", "hifld": "hifld_tline_m", "osm_line": "osm_line_m", "osm_minor": "osm_minor_m"}
UA = {"User-Agent": "FireScope-research/1.0"}


def _arcgis(url):
    lines, off = [], 0
    while True:
        r = requests.get(f"{url}/query", headers=UA, timeout=120, params={
            "where": "1=1", "geometry": ",".join(map(str, CA_BBOX)), "geometryType": "esriGeometryEnvelope",
            "inSR": 4326, "outSR": 4326, "spatialRel": "esriSpatialRelIntersects", "outFields": "OBJECTID",
            "returnGeometry": "true", "resultOffset": off, "resultRecordCount": 2000, "f": "geojson"})
        r.raise_for_status()
        feats = r.json().get("features", [])
        for f in feats:
            g = f.get("geometry") or {}
            parts = g.get("coordinates", [])
            lines += [parts] if g.get("type") == "LineString" else parts
        if len(feats) < 2000:
            return lines
        off += len(feats)


def _overpass(tags, cache_dir):
    """California split into 1-degree cells (one huge query times out); polite pacing; each
    finished cell is saved, so a rerun resumes instead of starting over."""
    os.makedirs(cache_dir, exist_ok=True)
    lines = []
    for la in range(int(CA_BBOX[1]), int(math.ceil(CA_BBOX[3]))):
        for lo in range(int(CA_BBOX[0]) - 1, int(math.ceil(CA_BBOX[2]))):
            cell_file = os.path.join(cache_dir, f"{'_'.join(tags)}_{la}_{lo}.json")
            if os.path.exists(cell_file):
                lines += json.load(open(cell_file))
                continue
            q = "[out:json][timeout:180];(" + "".join(
                f'way["power"="{t}"]({la},{lo},{la + 1},{lo + 1});' for t in tags) + ");out geom;"
            for attempt in range(9):
                try:
                    r = requests.post(OVERPASS[attempt % len(OVERPASS)], data={"data": q}, headers=UA, timeout=240)
                    if r.status_code == 429 or r.status_code >= 500:
                        raise requests.HTTPError(str(r.status_code))
                    r.raise_for_status()
                    els = r.json()["elements"]  # a mirror can answer 200 with an HTML page: retried like a 5xx (2026-12-05)
                    break
                except requests.RequestException:
                    if attempt == 8:
                        raise
                    time.sleep(20 * (attempt // len(OVERPASS) + 1))
            got = [[[p["lon"], p["lat"]] for p in w["geometry"]] for w in els if w.get("geometry")]
            json.dump(got, open(cell_file, "w"))
            lines += got
            time.sleep(2)
    return lines


def _densify(lines):
    out = []
    for ln in lines:
        for (x0, y0), (x1, y1) in zip(ln[:-1], ln[1:]):
            d = math.hypot((x1 - x0) * 111320 * math.cos(math.radians(y0)), (y1 - y0) * 110540)
            n = max(1, int(d // STEP_M))
            for k in range(n):
                out.append((y0 + (y1 - y0) * k / n, x0 + (x1 - x0) * k / n))
        if ln:
            out.append((ln[-1][1], ln[-1][0]))
    return np.radians(np.array(out, float))


def fetch(d):
    os.makedirs(d, exist_ok=True)
    srcs = {**{k: (lambda u=u: _arcgis(u)) for k, u in ARCGIS.items()},
            "osm_line": lambda: _overpass(["line"], os.path.join(d, "osm_cells")),
            "osm_minor": lambda: _overpass(["minor_line", "cable"], os.path.join(d, "osm_cells"))}
    for name, fn in srcs.items():
        path = os.path.join(d, f"{name}.npy")
        if os.path.exists(path):
            continue
        lines = fn()
        v = _densify(lines)
        np.save(path, v)
        print(f"{name}: {len(lines)} lines, {len(v)} vertices", flush=True)


def distances(d, lat, lon):
    """{column: distance metres (capped)} arrays for the given points."""
    from sklearn.neighbors import BallTree
    q = np.radians(np.c_[lat, lon])
    out = {}
    for name, col in COLS.items():
        path = os.path.join(d, f"{name}.npy")
        if not os.path.exists(path):
            continue
        tree = BallTree(np.load(path), metric="haversine")
        dist, _ = tree.query(q, k=1)
        out[col] = np.minimum(dist[:, 0] * 6371000, CAP_M)
    return out


def batch(d, inp, out):
    with open(inp, newline="") as f:
        rows = list(csv.DictReader(f))
    dist = distances(d, [float(r["lat"]) for r in rows], [float(r["lon"]) for r in rows])
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["lat", "lon", "acq_date", "fire"] + list(dist))
        w.writeheader()
        for i, r in enumerate(rows):
            w.writerow({**{k: r[k] for k in ("lat", "lon", "acq_date", "fire")},
                        **{c: round(float(v[i]), 1) for c, v in dist.items()}})
    print(json.dumps({c: {"median_m": float(np.median(v)), "within_1km": float(np.mean(v < 1000))} for c, v in dist.items()}))


def _last_edit(url):
    r = requests.get(url, params={"f": "json"}, headers=UA, timeout=60)
    r.raise_for_status()
    return (r.json().get("editingInfo") or {}).get("lastEditDate")


def refresh(d, state_path, out_path):
    """B2b daily ingestion: re-download only the ArcGIS sources whose lastEditDate changed (CEC is
    maintained; HIFLD is frozen since 2023 and pinned to its DataLumos archive if it disappears),
    then write per-tile distances for the v3.5+ grid. Returns True when anything changed."""
    from ml.live_features import land_tiles
    os.makedirs(d, exist_ok=True)
    state = json.load(open(state_path)) if os.path.exists(state_path) else {}
    changed = False
    for name, url in ARCGIS.items():
        path = os.path.join(d, f"{name}.npy")
        try:
            edit = _last_edit(url)
        except Exception as e:  # source unreachable: keep the last snapshot, say so loudly
            print(f"WARNING {name}: edit date unavailable ({type(e).__name__}); keeping previous snapshot", flush=True)
            continue
        if edit != state.get(name) or not os.path.exists(path):
            v = _densify(_arcgis(url))
            if len(v) < 1000:  # a broken or emptied layer must never replace a good snapshot
                print(f"WARNING {name}: only {len(v)} vertices returned; keeping previous snapshot", flush=True)
                continue
            np.save(path, v)
            state[name] = edit
            changed = True
            print(f"{name}: updated (last edit {edit}), {len(v)} vertices", flush=True)
    tiles = land_tiles()
    dist = distances(d, [t[0] for t in tiles], [t[1] for t in tiles])
    out = {f"{la:.1f},{lo:.1f}": {c: round(float(v[i]), 1) for c, v in dist.items()} for i, (la, lo) in enumerate(tiles)}
    json.dump({"built": time.strftime("%Y-%m-%d"), "sources": state, "tiles": out}, open(out_path, "w"))
    json.dump(state, open(state_path, "w"))
    return changed


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--dir", required=True)
    f.add_argument("--bbox", help="lon_min,lat_min,lon_max,lat_max (default California; West pilot: -124.7,35.0,-114.0,46.3)")
    b = sub.add_parser("batch")
    b.add_argument("--dir", required=True)
    b.add_argument("--inp", required=True)
    b.add_argument("--out", required=True)
    r = sub.add_parser("refresh")
    r.add_argument("--dir", required=True)
    r.add_argument("--state", required=True)
    r.add_argument("--out", required=True)
    a = ap.parse_args()
    if getattr(a, "bbox", None):
        CA_BBOX = tuple(float(x) for x in a.bbox.split(","))  # module global read by _arcgis and _overpass
        assert len(CA_BBOX) == 4 and CA_BBOX[0] < CA_BBOX[2] and CA_BBOX[1] < CA_BBOX[3], "bad --bbox"
    if a.cmd == "refresh":
        print("CHANGED" if refresh(a.dir, a.state, a.out) else "UNCHANGED")
    else:
        fetch(a.dir) if a.cmd == "fetch" else batch(a.dir, a.inp, a.out)
