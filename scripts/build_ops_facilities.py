"""Build backend/data/ops/facilities_ca.json once, offline (served by /api/ops/facilities).

Sources (public, no key):
  USGS National Structures Dataset, "Fire Stations/EMS Stations" (FCode 74026), public domain.
    HIFLD Open (the old fire-station source) was retired in 2025; its fire stations came from this
    USGS dataset. https://carto.nationalmap.gov/arcgis/rest/services/structures/MapServer/16
  CAL FIRE "Facilities for Wildland Fire Protection - Public View": active Air Attack Bases (AAB)
    and Helitack Bases (HB). Published publicly by CAL FIRE with its no-warranty disclaimer.

  python scripts/build_ops_facilities.py
"""
import datetime as dt
import json
import os

import requests

USGS = "https://carto.nationalmap.gov/arcgis/rest/services/structures/MapServer/16/query"
CALFIRE = ("https://jUJYIo9tSA7EHvfZ.svcs1.arcgis.com/jUJYIo9tSA7EHvfZ/arcgis/rest/services/"
           "CAL_FIRE_Facilities_for_Wildland_Fire_Protection_-_Public_View/FeatureServer/0/query")
OUT = os.path.join(os.path.dirname(__file__), "..", "backend", "data", "ops", "facilities_ca.json")
CALFIRE_TYPES = {"AAB": "air_attack_base", "HB": "helitack_base"}


def _pages(url, params):
    out, offset = [], 0
    while True:
        r = requests.get(url, params={**params, "f": "geojson", "outSR": 4326, "resultOffset": offset,
                                      "resultRecordCount": 1000}, timeout=60)
        r.raise_for_status()
        feats = r.json().get("features") or []
        out += feats
        if len(feats) < 1000:
            return out
        offset += 1000


def main():
    feats = []
    for f in _pages(USGS, {"where": "state='CA'", "outFields": "name,address,city", "orderByFields": "objectid"}):
        p, (lon, lat) = f["properties"], f["geometry"]["coordinates"][:2]
        feats.append({"kind": "fire_station", "name": p.get("name"), "address": p.get("address"),
                      "city": p.get("city"), "lat": round(lat, 5), "lon": round(lon, 5), "source": "usgs_nsd"})
    n_usgs = len(feats)
    for f in _pages(CALFIRE, {"where": "FACILITY_STATUS='Active' AND TYPE IN ('AAB','HB')",
                              "outFields": "NAME,TYPE,UNIT,ADDRESS,CITY", "orderByFields": "OBJECTID"}):
        p, (lon, lat) = f["properties"], f["geometry"]["coordinates"][:2]
        feats.append({"kind": CALFIRE_TYPES[p["TYPE"]], "name": p.get("NAME"), "address": p.get("ADDRESS"),
                      "city": p.get("CITY"), "unit": p.get("UNIT"), "lat": round(lat, 5), "lon": round(lon, 5),
                      "source": "calfire_facilities"})
    out = {"built": dt.date.today().isoformat(),
           "sources": {"usgs_nsd": {"url": USGS.rsplit("/", 1)[0], "license": "Public domain (USGS)", "count": n_usgs},
                       "calfire_facilities": {"url": CALFIRE.rsplit("/", 1)[0],
                                              "license": "Public CAL FIRE dataset, no warranty (CAL FIRE disclaimer)",
                                              "count": len(feats) - n_usgs}},
           "features": feats}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as fh:
        json.dump(out, fh, separators=(",", ":"))
    print(f"{len(feats)} facilities ({n_usgs} USGS fire stations) -> {OUT} ({os.path.getsize(OUT)} bytes)")


if __name__ == "__main__":
    main()
