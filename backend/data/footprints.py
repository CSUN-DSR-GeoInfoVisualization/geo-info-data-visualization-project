"""3D damage view data: Overture Maps building footprints joined to CAL FIRE DINS.

For each fire in the DINS archive (data/dins/), take every inspected structure
(the archive's damaged points plus the fire's "No Damage" points, fetched from
the same CAL FIRE layer), pull Overture building footprints inside their
bounding box (+200 m), and give each footprint the damage class of the nearest
DINS point within 30 m. DINS points no footprint claimed are kept as points
(the map draws them as columns), so no inspection is lost.

  python -m data.footprints build                       # the six largest-loss fires
  python -m data.footprints build --all                 # every DINS fire (resumable)
  python -m data.footprints build --fire 2025:Eaton --force
  python -m data.footprints link --perimeters <dir of perimeters_YYYY.json>   # which perimeters hold each fire

Build-time only dependencies (not in requirements.txt): duckdb, shapely.
Overture data: CDLA-Permissive-2.0 / ODbL (OpenStreetMap-derived parts).
"""
import argparse
import gzip
import json
import math
import os
import re
import time

FOOTPRINT_DIR = os.path.join(os.path.dirname(__file__), "footprints")
INDEX_PATH = os.path.join(FOOTPRINT_DIR, "index.json")
OVERTURE_RELEASE = "2026-11-18.0"
OVERTURE_BUILDINGS = (f"s3://overturemaps-us-west-2/release/{OVERTURE_RELEASE}"
                      "/theme=buildings/type=building/*.parquet")
MATCH_M = 30.0
PAD_M = 200.0
MAX_GZ_BYTES = 8 * 1024 * 1024
DEFAULT_FIRES = ("2025:Eaton", "2025:Palisades", "2018:Camp", "2017:Tubbs", "2018:Woolsey", "2021:Dixie")
CLASSES = {"Destroyed (>50%)": "Destroyed", "Major (25-50%)": "Major", "Minor (10-25%)": "Minor",
           "Affected (>0-10%)": "Affected", "No Damage": "No Damage"}


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-") or "fire"


def load_index():
    if not os.path.exists(INDEX_PATH):
        return {"fires": []}
    with open(INDEX_PATH) as f:
        return json.load(f)


def path_for(year, fire_id):
    return os.path.join(FOOTPRINT_DIR, f"{year}_{fire_id}.geojson.gz")


def incidents():
    """{(year, INCIDENTNUM): {name, year, incident, points[]}} from the DINS archive."""
    from data import dins_archive
    out = {}
    for name in sorted(os.listdir(dins_archive.ARCHIVE_DIR)):
        m = re.match(r"dins_(\d{4})\.json\.gz$", name)
        if not m:
            continue
        data = dins_archive.load_year(int(m.group(1))) or {}
        for f in data.get("features", []):
            p = f["properties"]
            key = (p["INCIDENT_YEAR"], p["INCIDENTNUM"])
            inc = out.setdefault(key, {"name": p["INCIDENTNAME"], "year": p["INCIDENT_YEAR"],
                                       "incident": p["INCIDENTNUM"], "points": []})
            inc["points"].append(p)
    # Stable, collision-free ids within a year (two "Creek" fires get the incident number appended).
    by_slug = {}
    for inc in out.values():
        by_slug.setdefault((inc["year"], slug(inc["name"])), []).append(inc)
    for (_, s), incs in by_slug.items():
        for inc in incs:
            inc["id"] = s if len(incs) == 1 else f"{s}-{slug(inc['incident'])}"
    return out


def fetch_no_damage(incident):
    """The fire's inspected-but-undamaged structures (the archive keeps only damaged ones)."""
    from data import dins_archive
    where = f"HAZARDTYPE = 'Fire' AND DAMAGE = 'No Damage' AND INCIDENTNUM = '{incident}'"
    feats, offset = [], 0
    while True:
        page = dins_archive._get({"where": where, "outFields": dins_archive.FIELDS, "outSR": "4326",
                                  "f": "geojson", "orderByFields": "OBJECTID",
                                  "resultOffset": offset, "resultRecordCount": 2000})
        got = page.get("features") or []
        feats.extend(f["properties"] for f in got)
        if len(got) < 2000:
            break
        offset += 2000
        time.sleep(1)  # polite paging
    lat0, lat1, lon0, lon1 = dins_archive.CA_BBOX
    return [p for p in feats if p.get("LATITUDE") is not None and p.get("LONGITUDE") is not None
            and lat0 <= p["LATITUDE"] <= lat1 and lon0 <= p["LONGITUDE"] <= lon1]


def _connect():
    import duckdb
    con = duckdb.connect()
    con.execute("INSTALL httpfs; LOAD httpfs; INSTALL spatial; LOAD spatial;"
                "SET s3_region='us-west-2'; SET enable_object_cache=true;")
    return con


def overture_buildings(con, bbox):
    """[(wkb, height, num_floors)] for Overture buildings whose bbox lies inside `bbox`."""
    w, s, e, n = bbox
    return con.execute(
        f"""SELECT ST_AsWKB(geometry), height, num_floors FROM read_parquet('{OVERTURE_BUILDINGS}')
            WHERE bbox.xmin >= ? AND bbox.xmax <= ? AND bbox.ymin >= ? AND bbox.ymax <= ?""",
        [w, e, s, n]).fetchall()


def _structure(p):
    return {"damage": CLASSES[p["DAMAGE"]], "address": p.get("SITEADDRESS") or None,
            "type": p.get("STRUCTURETYPE") or None, "category": p.get("STRUCTURECATEGORY") or None,
            "lon": round(p["LONGITUDE"], 6), "lat": round(p["LATITUDE"], 6)}


def _round(coords):
    if coords and isinstance(coords[0], (int, float)):
        return [round(coords[0], 6), round(coords[1], 6)]
    return [_round(c) for c in coords]


def build_fire(con, inc, no_damage):
    import numpy as np
    import shapely
    import shapely.geometry
    pts = [p for p in inc["points"] if p.get("DAMAGE") in CLASSES] + no_damage
    lons = np.array([p["LONGITUDE"] for p in pts])
    lats = np.array([p["LATITUDE"] for p in pts])
    lat_c = float(lats.mean())
    kx, ky = 111320.0 * math.cos(math.radians(lat_c)), 110540.0  # metres per degree
    pad_x, pad_y = PAD_M / kx, PAD_M / ky
    bbox = (lons.min() - pad_x, lats.min() - pad_y, lons.max() + pad_x, lats.max() + pad_y)
    rows = overture_buildings(con, bbox)

    to_m = lambda xy: np.column_stack([xy[:, 0] * kx, xy[:, 1] * ky])
    point_m = shapely.points(to_m(np.column_stack([lons, lats])))
    geoms = shapely.from_wkb([r[0] for r in rows]) if rows else np.array([])
    geoms_m = shapely.transform(geoms, to_m) if len(geoms) else geoms
    fi = pi = np.array([], dtype=int)
    if len(geoms):
        (fi, pi), _ = shapely.STRtree(point_m).query_nearest(
            geoms_m, max_distance=MATCH_M, return_distance=True, all_matches=False)

    structures = [_structure(p) for p in pts]
    covered = set()
    features = []
    tol = 0.0
    for attempt in range(4):
        features = []
        for g_i, p_i in zip(fi.tolist(), pi.tolist()):
            _, h, floors = rows[g_i]
            height = float(h) if h else (float(floors) * 3.0 if floors else 4.0)
            g = geoms[g_i]
            if tol:
                g = shapely.simplify(g, tol / kx, preserve_topology=True)
            features.append({"type": "Feature", "geometry": {"type": g.geom_type,
                             "coordinates": _round(shapely.geometry.mapping(g)["coordinates"])},
                             "properties": {"damage": structures[p_i]["damage"], "height": round(height, 1),
                                            "s": p_i}})
            covered.add(p_i)
        for s_i, st in enumerate(structures):
            if s_i not in covered:
                features.append({"type": "Feature", "geometry": {"type": "Point",
                                 "coordinates": [st["lon"], st["lat"]]},
                                 "properties": {"damage": st["damage"], "s": s_i}})
        counts = {c: 0 for c in CLASSES.values()}
        for st in structures:
            counts[st["damage"]] += 1
        body = {"type": "FeatureCollection", "fire": inc["name"], "year": inc["year"],
                "incident": inc["incident"], "started": inc["points"][0].get("INCIDENTSTARTDATE"),
                "counts": counts, "footprints": len(fi), "unmatched": len(structures) - len(covered),
                "bbox": [round(v, 6) for v in bbox], "overture_release": OVERTURE_RELEASE,
                "sources": ["CAL FIRE DINS", f"Overture Maps Foundation ({OVERTURE_RELEASE})"],
                "structures": structures, "features": features}
        raw = json.dumps(body, separators=(",", ":")).encode()
        gz = gzip.compress(raw, compresslevel=9, mtime=0)
        if len(gz) <= MAX_GZ_BYTES:
            return body, gz, len(rows)
        tol = 0.5 * (2 ** attempt)  # metres
        covered = set()
    return body, gz, len(rows)


def combine_year(year, index=None):
    """One year's fires merged into a single gzip body for the 3D view's "All fires": structures
    concatenated (each with `f`, its fire's position in `fires`), feature `s` offsets shifted.
    Built from the per-fire files on request (no duplicate data in the repo)."""
    entries = [f for f in (index or load_index())["fires"] if f.get("year") == year]
    fires, structures, features = [], [], []
    counts = {c: 0 for c in CLASSES.values()}
    for e in sorted(entries, key=lambda e: e["id"]):
        path = path_for(e["year"], e["id"])
        if not os.path.exists(path):
            continue
        with gzip.open(path, "rb") as fh:
            body = json.loads(fh.read())
        k, off = len(fires), len(structures)
        fires.append({"id": e["id"], "name": body["fire"], "incident": body.get("incident"),
                      "started": body.get("started"), "counts": body["counts"], "bbox": body.get("bbox"),
                      "perimeters": e.get("perimeters", [])})
        for st in body["structures"]:
            st["f"] = k
            structures.append(st)
        for ft in body["features"]:
            ft["properties"]["s"] += off
            features.append(ft)
        for c, n in body["counts"].items():
            counts[c] = counts.get(c, 0) + n
    boxes = [f["bbox"] for f in fires if f["bbox"]]
    bbox = [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)] if boxes else None
    out = {"type": "FeatureCollection", "year": year, "fires": fires, "counts": counts, "bbox": bbox,
           "overture_release": OVERTURE_RELEASE, "structures": structures, "features": features}
    return gzip.compress(json.dumps(out, separators=(",", ":")).encode(), compresslevel=6, mtime=0)


DAMAGE_ORDER = list(CLASSES.values())  # Destroyed, Major, Minor, Affected, No Damage


def year_points(year, index=None):
    """The light payload the 3D view loads first: every inspected building of the year as a point,
    flat [lon, lat, damage, fire, ...] (damage = position in DAMAGE_ORDER, fire = position in `fires`;
    5 dp ~ 1 m). Per-fire `n` gives each fire's offset, so point i of fire k is that fire file's
    structure i. Footprint polygons stay in the per-fire files, loaded only when zoomed in."""
    entries = [f for f in (index or load_index())["fires"] if f.get("year") == year]
    fires, pts = [], []
    counts = {c: 0 for c in DAMAGE_ORDER}
    for e in sorted(entries, key=lambda e: e["id"]):
        path = path_for(e["year"], e["id"])
        if not os.path.exists(path):
            continue
        with gzip.open(path, "rb") as fh:
            body = json.loads(fh.read())
        k = len(fires)
        fires.append({"id": e["id"], "name": body["fire"], "incident": body.get("incident"),
                      "started": body.get("started"), "counts": body["counts"], "bbox": body.get("bbox"),
                      "perimeters": e.get("perimeters", []), "n": len(body["structures"])})
        for st in body["structures"]:
            pts.extend((round(st["lon"], 5), round(st["lat"], 5), DAMAGE_ORDER.index(st["damage"]), k))
        for c, n in body["counts"].items():
            counts[c] = counts.get(c, 0) + n
    boxes = [f["bbox"] for f in fires if f["bbox"]]
    bbox = [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)] if boxes else None
    out = {"year": year, "damage": DAMAGE_ORDER, "fires": fires, "counts": counts, "bbox": bbox, "points": pts}
    return gzip.compress(json.dumps(out, separators=(",", ":")).encode(), compresslevel=9, mtime=0)


def build(selectors=None, everything=False, force=False):
    os.makedirs(FOOTPRINT_DIR, exist_ok=True)
    incs = incidents()
    if everything:
        todo = sorted(incs.values(), key=lambda i: -len(i["points"]))
    else:
        wanted = [s.split(":", 1) for s in (selectors or DEFAULT_FIRES)]
        todo = []
        for y, name in wanted:
            hits = [i for i in incs.values() if i["year"] == int(y) and i["name"].lower() == name.lower()]
            if not hits:
                print(f"{y}:{name}: no DINS incident in the archive, skipped")
            todo.extend(sorted(hits, key=lambda i: -len(i["points"]))[:1])
    index = {f["id"] + f"@{f['year']}": f for f in load_index()["fires"]}
    con = None
    for inc in todo:
        key = f"{inc['id']}@{inc['year']}"
        path = path_for(inc["year"], inc["id"])
        if not force and key in index and os.path.exists(path):
            print(f"{key}: done already, skipped")
            continue
        t = time.time()
        con = con or _connect()
        try:
            no_damage = fetch_no_damage(inc["incident"])
        except Exception as e:  # loud, but the damaged buildings still get built
            print(f"{key}: WARNING no-damage fetch failed ({e}); building damaged structures only")
            no_damage = []
        body, gz, scanned = build_fire(con, inc, no_damage)
        with open(path, "wb") as f:
            f.write(gz)
        index[key] = {"id": inc["id"], "year": inc["year"], "name": inc["name"], "incident": inc["incident"],
                      "counts": body["counts"], "footprints": body["footprints"], "unmatched": body["unmatched"],
                      "bbox": body["bbox"], "bytes": len(gz)}
        _write_index(index)
        print(f"{key}: {len(body['structures'])} DINS structures, {scanned} Overture buildings in bbox, "
              f"{body['footprints']} footprints matched, {body['unmatched']} unmatched points, "
              f"{len(gz) / 1e6:.2f} MB gz, {time.time() - t:.0f}s")
    total = sum(f["bytes"] for f in index.values())
    print(f"total: {len(index)} fires, {total / 1e6:.2f} MB")


def link(perimeter_dir, min_points=3, min_share=0.02):
    """Record, per fire, the perimeter names (same year) that contain its inspected buildings, so the History
    page can open the right 3D fire from any perimeter (2026-12-01: names differ between DINS and the perimeters,
    e.g. "LNU Lightning Cmplx" vs its member fires Hennessey / Walbridge; name matching missed 77 of 334 fires and
    bounding boxes matched unrelated neighbours). A perimeter counts if it holds >= min_points buildings or
    >= min_share of the fire's buildings, whichever is larger."""
    from shapely import STRtree, points
    from shapely.geometry import shape
    index = {f["id"] + f"@{f['year']}": f for f in load_index()["fires"]}
    per_year = {}
    for key, f in index.items():
        y = f["year"]
        if y not in per_year:
            pf = os.path.join(perimeter_dir, f"perimeters_{y}.json")
            feats = json.load(open(pf)) if os.path.exists(pf) else []
            geoms, names = [], []
            for ft in feats:
                try:
                    g = shape(ft["geometry"])
                except Exception:  # malformed polygon: skipped, never guessed
                    continue
                geoms.append(g); names.append(str((ft.get("properties") or {}).get("FIRE_NAME") or "").strip())
            per_year[y] = (STRtree(geoms), names) if geoms else None
        if not per_year[y] or not os.path.exists(path_for(y, f["id"])):
            f["perimeters"] = []
            continue
        tree, names = per_year[y]
        st = json.load(gzip.open(path_for(y, f["id"])))["structures"]
        pts = points([s["lon"] for s in st], [s["lat"] for s in st])
        pi, gi = tree.query(pts, predicate="intersects")
        hits = {}
        for g in set(map(int, gi)):
            hits[names[g]] = hits.get(names[g], 0) + int((gi == g).sum())
        need = max(min_points, math.ceil(min_share * len(st)))
        f["perimeters"] = sorted(n for n, c in hits.items() if n and c >= need)
    _write_index(index)
    linked = sum(1 for f in index.values() if f.get("perimeters"))
    print(f"linked {linked} of {len(index)} fires to at least one perimeter")


def _write_index(index):
    fires = sorted(index.values(), key=lambda f: (-f["year"], f["name"]))
    tmp = INDEX_PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"overture_release": OVERTURE_RELEASE, "fires": fires}, f, separators=(",", ":"))
    os.replace(tmp, INDEX_PATH)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--fire", action="append", help="YEAR:INCIDENTNAME, repeatable")
    b.add_argument("--all", action="store_true", help="every fire in the DINS archive, largest first")
    b.add_argument("--force", action="store_true")
    lk = sub.add_parser("link")
    lk.add_argument("--perimeters", required=True, help="directory with perimeters_YYYY.json")
    a = ap.parse_args()
    if a.cmd == "link":
        link(a.perimeters)
    else:
        build(a.fire, a.all, a.force)
