"""Day-by-day fire growth for the History page's Play years view (owner 2026-12-03).

Per fire (CAL FIRE FRAP perimeter) and day: the area burned so far and the day's active detections, built from NASA
FIRMS satellite detections (two sensors: MODIS 2000-11 onward, VIIRS S-NPP 2012 onward). The burned area is the union
of every detection so far, drawn at its sensor's footprint (VIIRS 375 m, MODIS 1 km), clipped to the fire's real final
perimeter, so growth never spills outside what actually burned. A detection belongs to a fire when it lies inside the
perimeter between the start date - 3 d and the containment date + 3 d (no containment: start + 120 d), the same rule as
the training labels. Start = reported start (or first detection); end = containment date (or last detection + 1 d).
Fires with no detections keep start/end only ("growth": false): the page draws their final outline for that span.

Build (needs the local archives; output ships in the website as static files):
  python -m data.fire_growth --firms ~/firescope_backfill/firms_archive --perims ~/firescope_backfill/perimeter_cache --years 2000-2025
Output: frontend/public/history-data/growth/<year>.json = {"year", "fires": [{"id", "name", "acres", "start", "end", "growth",
  "steps": [{"d": "YYYY-MM-DD", "area": <GeoJSON geometry>, "active": [[lon, lat], ...]}]}]}
"""
import argparse
import datetime as dt
import json
import os

DIR = os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "public", "history-data", "growth")  # static, served by Netlify
FOOT_DEG = {"viirs": 0.0034, "modis": 0.009}  # half-footprint in degrees (375 m / 1 km pixels)
SIMPLIFY_DEG = 0.0015


def _day(ms):
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).date() if ms else None


def build_year(year, perims, detections, outlines=False):
    """perims: GeoJSON features (FRAP); detections: DataFrame lat, lon, acq_date (date), sensor. Returns the year dict.
    outlines=True (WFIGS fallback years, which the site has no perimeter API for): fires without detections carry their
    simplified final outline, so the page can still draw them."""
    from shapely.geometry import shape, mapping, Point, box
    from shapely.ops import unary_union
    from shapely import STRtree
    feats = [f for f in perims if f.get("geometry")]
    geoms = [shape(f["geometry"]).buffer(0) for f in feats]
    tree = STRtree(geoms)
    win = []
    for f in feats:
        p = f["properties"]
        a, c = _day(p.get("ALARM_DATE")), _day(p.get("CONT_DATE"))
        win.append((a - dt.timedelta(days=3) if a else None, (c + dt.timedelta(days=3)) if c else (a + dt.timedelta(days=120) if a else None)))
    hits = {}
    for r in detections.itertuples():
        pt = Point(r.lon, r.lat)
        for j in tree.query(pt):
            lo, hi = win[j]
            if (lo is None or lo <= r.acq_date) and (hi is None or r.acq_date <= hi) and geoms[j].contains(pt):
                hits.setdefault(int(j), []).append((r.acq_date, r.lon, r.lat, r.sensor))
                break
    fires = []
    for j, f in enumerate(feats):
        p = f["properties"]
        a, c = _day(p.get("ALARM_DATE")), _day(p.get("CONT_DATE"))
        det = sorted(hits.get(j, []))
        start = min([d for d in (a, det[0][0] if det else None) if d], default=None)
        end = c or ((det[-1][0] + dt.timedelta(days=1)) if det else a)
        if start is None:
            continue
        out = {"id": str(p.get("OBJECTID") or j), "name": p.get("FIRE_NAME") or "Unnamed", "acres": round(float(p.get("GIS_ACRES") or 0)),
               "start": start.isoformat(), "end": (end or start).isoformat(), "growth": bool(det), "steps": []}
        if det:
            so_far, last_area = [], 0.0
            for d in sorted({x[0] for x in det}):
                today = [x for x in det if x[0] == d]
                so_far += [box(lon - FOOT_DEG[s], lat - FOOT_DEG[s], lon + FOOT_DEG[s], lat + FOOT_DEG[s]) for _, lon, lat, s in today]
                area = unary_union(so_far).intersection(geoms[j]).simplify(SIMPLIFY_DEG)
                so_far = [area]  # keep the running union small
                step = {"d": d.isoformat(), "active": sorted({(round(lon, 3), round(lat, 3)) for _, lon, lat, _ in today})}
                if area.area > last_area * 1.001:
                    step["area"] = json.loads(json.dumps(mapping(area)), parse_float=lambda v: round(float(v), 4))
                    last_area = area.area
                out["steps"].append(step)
        if outlines and not det:
            out["outline"] = json.loads(json.dumps(mapping(geoms[j].simplify(SIMPLIFY_DEG))), parse_float=lambda v: round(float(v), 4))
        fires.append(out)
    return {"year": year, "fires": fires}


def _load_detections(firms_dir, year):
    import pandas as pd
    parts = []
    for sensor in ("modis", "viirs"):
        f = os.path.join(firms_dir, f"{sensor}_{year}_CA.csv")
        if not os.path.exists(f):
            continue
        d = pd.read_csv(f, usecols=["latitude", "longitude", "acq_date", "confidence", "type"], low_memory=False)
        d = d[d["type"] == 0]  # vegetation fire (drops static industrial sources and offshore)
        d = d[d["confidence"].astype(str) != "l"] if sensor == "viirs" else d[pd.to_numeric(d["confidence"], errors="coerce") >= 30]
        parts.append(pd.DataFrame({"lat": d["latitude"], "lon": d["longitude"], "acq_date": pd.to_datetime(d["acq_date"]).dt.date, "sensor": sensor}))
    return pd.concat(parts) if parts else pd.DataFrame(columns=["lat", "lon", "acq_date", "sensor"])


def _wfigs_year(perim_dir, year):
    """FRAP publishes a year's perimeters only after it ends (2026-12-04: perimeters_2026.json is empty), so the current
    year falls back to the federal WFIGS California perimeters (wfigs_ca_*.json), mapped to FRAP's field names."""
    import glob
    lo, hi = dt.datetime(year, 1, 1, tzinfo=dt.timezone.utc).timestamp() * 1000, dt.datetime(year + 1, 1, 1, tzinfo=dt.timezone.utc).timestamp() * 1000
    out, seen = [], set()
    for f in sorted(glob.glob(os.path.join(perim_dir, "wfigs_ca_*.json")), reverse=True):  # wfigs_ca_live.json (daily job) first: newest wins
        d = json.load(open(f))
        for ft in d["features"] if isinstance(d, dict) else d:
            p, t = ft.get("properties") or {}, (ft.get("properties") or {}).get("attr_FireDiscoveryDateTime")
            uid = p.get("attr_UniqueFireIdentifier")
            if not ft.get("geometry") or not t or not lo <= t < hi or uid in seen:
                continue
            seen.add(uid)
            out.append({"type": "Feature", "geometry": ft["geometry"], "properties": {
                "OBJECTID": uid, "FIRE_NAME": (p.get("poly_IncidentName") or "Unnamed").title(),
                "GIS_ACRES": p.get("poly_GISAcres") or p.get("attr_IncidentSize") or 0,
                "ALARM_DATE": t, "CONT_DATE": p.get("attr_ContainmentDateTime")}})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--firms", required=True); ap.add_argument("--perims", required=True); ap.add_argument("--years", default="2000-2025")
    a = ap.parse_args()
    y0, y1 = (int(v) for v in a.years.split("-"))
    os.makedirs(DIR, exist_ok=True)
    for y in range(y0, y1 + 1):
        pf = os.path.join(a.perims, f"perimeters_{y}.json")
        perims = []
        if os.path.exists(pf):
            d = json.load(open(pf)); perims = d["features"] if isinstance(d, dict) else d
        wfigs = not perims
        if wfigs:
            perims = _wfigs_year(a.perims, y)
        if not perims:
            print(y, "no perimeters"); continue
        out = build_year(y, perims, _load_detections(a.firms, y), outlines=wfigs)
        body = json.dumps(out, separators=(",", ":")).encode()
        path = os.path.join(DIR, f"{y}.json")
        open(path + ".tmp", "wb").write(body); os.replace(path + ".tmp", path)
        grown = sum(1 for f in out["fires"] if f["growth"])
        print(y, "fires", len(out["fires"]), "| with daily growth", grown, f"| {len(body) / 1e6:.1f} MB", flush=True)


if __name__ == "__main__":
    main()
