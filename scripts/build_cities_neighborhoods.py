"""One zone level, "Cities & neighborhoods" (Ido, 2026-11-29): Census cities & towns merged with
real neighborhoods, deduplicated so every point belongs to at most one zone.

- A city that has neighborhood polygons is represented by its neighborhoods, each CLIPPED to the
  city's own boundary (Zillow polygons spill into neighbouring cities and CDPs); a neighborhood less
  than 20 % inside its city is a separate place and is dropped (the place keeps it). The part of
  the city they don't cover becomes "Other areas, <City>" (dropped if under 0.5 km²).
- Every other city / town (incorporated or CDP) keeps its own polygon.
- Zone names are unique: neighborhoods "Name, City"; places their plain name, plus ", <County>
  County" only where two places share a name.

  python scripts/build_cities_neighborhoods.py    (reads boundaries/places.json + neighborhoods.json)
Writes backend/data/boundaries/neighborhoods.json (the zone level keeps its API name).
"""
import collections
import json
import os
import sys

from shapely.geometry import mapping, shape
from shapely.ops import unary_union

D = os.path.join(os.path.dirname(__file__), "..", "backend", "data", "boundaries")
MIN_KM2 = 0.5
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))


def km2(g):
    lat = g.centroid.y
    return g.area * 111.32 * 111.32 * abs(__import__("math").cos(__import__("math").radians(lat)))


def main():
    from data.zone_resolver import _resolve_county_polygon
    places = json.load(open(os.path.join(D, "places.json")))["features"]
    nb_src = os.path.join(D, "neighborhoods_real.json")
    nbhds = json.load(open(nb_src))["features"]
    by_city = collections.defaultdict(list)
    for f in nbhds:
        by_city[f["properties"]["city"]].append(f)
    out = []
    covered_cities = set()
    city_geom = {p["properties"]["name"]: shape(p["geometry"]).buffer(0) for p in places if p["properties"].get("kind") == "city"}
    clipped = {}
    for city, fs in by_city.items():
        cg = city_geom.get(city)
        keep = []
        for f in fs:
            g = shape(f["geometry"]).buffer(0)
            inside = g.intersection(cg) if cg is not None else g
            if inside.is_empty or inside.area < 0.2 * g.area:
                continue  # really another place (e.g. Piedmont inside Oakland): the place keeps it
            keep.append((f, inside))
        clipped[city] = keep
    for p in places:
        pp = p["properties"]
        city_name = pp["name"]
        if pp.get("kind") == "city" and city_name in by_city:
            covered_cities.add(city_name)
            geom = shape(p["geometry"]).buffer(0)
            hoods = unary_union([g for _, g in clipped[city_name]])
            rest = geom.difference(hoods)
            if not rest.is_empty and km2(rest) >= MIN_KM2:
                out.append({"type": "Feature", "geometry": mapping(rest),
                            "properties": {"name": f"Other areas, {city_name}", "kind": "city remainder",
                                           "city": city_name, "source": "U.S. Census TIGER places minus neighborhoods"}})
            continue
        out.append({"type": "Feature", "geometry": p["geometry"],
                    "properties": {"name": city_name, "kind": pp.get("kind"), "id": pp.get("id"),
                                   "source": "U.S. Census TIGER places (BAS 2026)"}})
    for f, g in [x for v in clipped.values() for x in v]:
        q = f["properties"]
        out.append({"type": "Feature", "geometry": mapping(g),
                    "properties": {"name": f'{q["name"]}, {q["city"]}', "kind": "neighborhood", "city": q["city"],
                                   "source": q["source"], "license": q["license"]}})
    missing = sorted(set(by_city) - covered_cities)
    names = collections.Counter(f["properties"]["name"] for f in out)
    seen = collections.Counter()
    for f in out:
        n = f["properties"]["name"]
        if names[n] > 1:
            g = shape(f["geometry"])
            c = (_resolve_county_polygon(g.representative_point().y, g.representative_point().x) or {}).get("name")
            n = f"{n}, {c} County" if c else n
        seen[n] += 1
        f["properties"]["zone"] = n if seen[n] == 1 else f"{n} ({seen[n]})"
    zones = [f["properties"]["zone"] for f in out]
    assert len(zones) == len(set(zones))
    json.dump({"type": "FeatureCollection",
               "attribution": "U.S. Census TIGER; neighborhoods: City of San Jose, DataSF, Zillow (CC BY-SA 3.0)",
               "features": out}, open(os.path.join(D, "neighborhoods.json"), "w"), separators=(",", ":"))
    kinds = collections.Counter(f["properties"]["kind"] for f in out)
    print(f"{len(out)} zones: {dict(kinds)} | cities replaced by neighborhoods: {len(covered_cities)} | "
          f"neighborhood cities with no matching place: {missing}")


if __name__ == "__main__":
    main()
