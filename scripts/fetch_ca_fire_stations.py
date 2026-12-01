"""Fetch California fire stations into frontend/src/Data/ca-fire-stations.json (run by hand, offline).

Source: USGS The National Map, National Structures Dataset, layer "Fire Stations/EMS Stations"
(https://carto.nationalmap.gov/arcgis/rest/services/structures/MapServer/51), public domain.
This is the dataset HIFLD's "Fire Stations" layer was built from; HIFLD Open itself was retired on
2025-08-26 and its NASA NCCS mirror refused connections on 2026-12-01, so we read the USGS original.

Usage: python3 scripts/fetch_ca_fire_stations.py
"""
import datetime
import json
import os
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL = "https://carto.nationalmap.gov/arcgis/rest/services/structures/MapServer/51/query"
COUNTIES = os.path.join(ROOT, "frontend/src/Data/california-counties.json")
OUT = os.path.join(ROOT, "frontend/src/Data/ca-fire-stations.json")


def inside(lon, lat, rings):
    hit = False
    for r in rings:
        j = len(r) - 1
        for i in range(len(r)):
            xi, yi = r[i][0], r[i][1]
            xj, yj = r[j][0], r[j][1]
            if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
                hit = not hit
            j = i
    return hit


def main():
    feats, offset = [], 0
    while True:
        q = urllib.parse.urlencode({
            "where": "STATE='CA'", "outFields": "NAME,CITY,LOADDATE", "outSR": 4326,
            "resultOffset": offset, "resultRecordCount": 2000, "orderByFields": "OBJECTID", "f": "geojson",
        })
        with urllib.request.urlopen(f"{URL}?{q}", timeout=120) as r:
            page = json.load(r)["features"]
        feats += page
        if len(page) < 2000:
            break
        offset += 2000

    counties = []
    for f in json.load(open(COUNTIES))["features"]:
        g = f["geometry"]
        polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        counties.append((f["properties"]["name"], [ring for p in polys for ring in p]))

    rows = []
    for f in feats:
        lon, lat = f["geometry"]["coordinates"][:2]
        p = {k.upper(): v for k, v in f["properties"].items()}
        county = next((n for n, rings in counties if inside(lon, lat, rings)), "")
        if not county:  # shoreline stations just outside the generalized county outlines
            county = min(counties, key=lambda c: min((x - lon) ** 2 + (y - lat) ** 2 for ring in c[1] for x, y in ring))[0]
        name = (p.get("NAME") or "").strip()
        if not name:
            continue
        rows.append([name, (p.get("CITY") or "").strip().title(), county, round(lat, 5), round(lon, 5)])
    rows.sort(key=lambda r: (r[2], r[0]))
    out = {
        "source": "USGS National Structures Dataset, Fire Stations/EMS Stations (public domain), "
                  "carto.nationalmap.gov structures/MapServer/51; lineage of HIFLD Fire Stations",
        "fetched": datetime.date.today().isoformat(),
        "fields": ["name", "city", "county", "lat", "lon"],
        "rows": rows,
    }
    json.dump(out, open(OUT, "w"), separators=(",", ":"))
    print(len(feats), "features,", len(rows), "rows,", sum(1 for r in rows if not r[2]), "without county ->", OUT)


if __name__ == "__main__":
    main()
