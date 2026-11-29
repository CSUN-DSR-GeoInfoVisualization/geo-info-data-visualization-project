"""N2: California neighborhood zones, one polygon per real neighborhood.

Sources, per city (an official city layer replaces the older Zillow one for that city):
  - Zillow Neighborhoods, California (CC BY-SA 3.0, credit Zillow; 2008 release mirrored at
    github.com/stepps00/zillow-neighborhoods): 948 neighborhoods in 25 cities.
  - City of San Jose, "Neighborhoods" (2020, official; geo.sanjoseca.gov OPN_OpenDataService layer 549).
  - City and County of San Francisco, "Analysis Neighborhoods" (official; data.sfgov.org j2bu-swwd).
Every feature keeps city, name, source, license. Output: backend/data/boundaries/neighborhoods_v2.json

  python scripts/build_neighborhoods.py --zillow-shp <ZillowNeighborhoods-CA.shp>
"""
import argparse
import json
import os

import requests
import shapefile

OUT = os.path.join(os.path.dirname(__file__), "..", "backend", "data", "boundaries", "neighborhoods_v2.json")
UA = {"User-Agent": "FireScope-research/1.0"}
OFFICIAL = {
    "San Jose": {"url": "https://geo.sanjoseca.gov/server/rest/services/OPN/OPN_OpenDataService/MapServer/549/query",
                 "source": "City of San Jose, Neighborhoods (2020)", "license": "City of San Jose open data"},
    "San Francisco": {"url": "https://data.sfgov.org/resource/j2bu-swwd.geojson",
                      "source": "City and County of San Francisco, Analysis Neighborhoods", "license": "PDDL 1.0 (DataSF)"},
}


def _round(coords):
    if isinstance(coords[0], (int, float)):
        return [round(coords[0], 5), round(coords[1], 5)]
    return [_round(c) for c in coords]


def _arcgis(url):
    feats, off = [], 0
    while True:
        r = requests.get(url, params={"where": "1=1", "outFields": "*", "outSR": 4326, "f": "geojson",
                                      "resultOffset": off, "resultRecordCount": 1000}, headers=UA, timeout=120)
        r.raise_for_status()
        fs = r.json().get("features", [])
        feats += fs
        if len(fs) < 1000:
            return feats
        off += len(fs)


def _name(props):
    for k in ("NAME", "Name", "name", "nhood", "NHOOD", "NEIGHBORHOOD", "Neighborhood", "NBHD_NAME", "NBHDNAME"):
        if props.get(k):
            return str(props[k]).strip()
    return None


def main(zillow_shp):
    feats = []
    r = shapefile.Reader(zillow_shp)
    for sr in r.iterShapeRecords():
        city = sr.record["CITY"]
        if city in OFFICIAL:
            continue
        g = sr.shape.__geo_interface__
        feats.append({"type": "Feature", "geometry": {"type": g["type"], "coordinates": _round(g["coordinates"])},
                      "properties": {"id": f"zillow-{sr.record['REGIONID']}", "name": sr.record["NAME"], "city": city,
                                     "source": "Zillow Neighborhoods (2008 release)", "license": "CC BY-SA 3.0 (credit: Zillow)"}})
    for city, src in OFFICIAL.items():
        if src["url"].endswith(".geojson"):
            rr = requests.get(src["url"], headers=UA, timeout=120, allow_redirects=True)
            rr.raise_for_status()
            fs = rr.json()["features"]
        else:
            fs = _arcgis(src["url"])
        for i, f in enumerate(fs):
            name = _name(f.get("properties") or {})
            if not name or not f.get("geometry"):
                continue
            feats.append({"type": "Feature", "geometry": {"type": f["geometry"]["type"], "coordinates": _round(f["geometry"]["coordinates"])},
                          "properties": {"id": f"{city.lower().replace(' ', '-')}-{i}", "name": name, "city": city,
                                         "source": src["source"], "license": src["license"]}})
        print(f"{city}: {sum(1 for f in feats if f['properties']['city'] == city)} official neighborhoods")
    json.dump({"type": "FeatureCollection", "attribution": "Neighborhoods: Zillow (CC BY-SA 3.0); City of San Jose; DataSF",
               "features": feats}, open(OUT, "w"), separators=(",", ":"))
    cities = sorted({f["properties"]["city"] for f in feats})
    print(f"{len(feats)} neighborhoods in {len(cities)} cities -> {OUT} ({os.path.getsize(OUT) / 1e6:.1f} MB)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--zillow-shp", required=True)
    main(ap.parse_args().zillow_shp)
